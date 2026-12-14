# packages/backend/app/main.py

from contextlib import asynccontextmanager
import json
import logging
import re
import secrets
from fastapi import FastAPI, HTTPException, Depends, BackgroundTasks, Header
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
import httpx
from uuid import uuid4
from app.database import init_db, get_db, session_scope, engine
from app.config import (
    AGENT_URL,
    ALLOWED_ORIGINS,
    USE_MOCK_AGENT,
    CHAT_SUMMARY_TRIGGER,
    CHAT_SUMMARY_KEEP,
    CHAT_SUMMARY_RE_EVERY,
    DECISION_SEARCH_MIN_SCORE,
    INTERNAL_API_TOKEN,
    JWT_SECRET,
)
from app import schemas, crud, serializers, agent_client, models, auth
from app.auth import get_current_user

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    if not INTERNAL_API_TOKEN:
        logger.warning(
            "INTERNAL_API_TOKEN is not set — /internal/* routes are unauthenticated. "
            "Set it in .env (same value for the backend and the agent) before deploying."
        )
    if not JWT_SECRET:
        logger.warning(
            "JWT_SECRET is not set — login tokens are signed with a public dev key "
            "and anyone can forge one. Set it in .env before deploying: "
            'python -c "import secrets; print(secrets.token_urlsafe(32))"'
        )
    yield


app = FastAPI(title="Zero to One API", version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["*"],
    max_age=600,
)

# ── Auth ──────────────────────────────────────────────────────────

def _serialize_user(user: models.User) -> schemas.UserResponse:
    return schemas.UserResponse(
        id=str(user.id),
        email=user.email,
        display_name=user.display_name,
    )


@app.post("/api/v1/auth/register", response_model=schemas.TokenResponse, status_code=201)
def register(
    body: schemas.RegisterRequest,
    db: Session = Depends(get_db),
    x_user_id: str | None = Header(default=None),
):
    # stored lowercase so "Me@x.com" and "me@x.com" cannot become two accounts
    email = body.email.strip().lower()

    if db.query(models.User).filter(models.User.email == email).first():
        raise HTTPException(status_code=409, detail="That email is already registered")

    user = None
    key = (x_user_id or "").strip()
    if key:
        candidate = db.query(models.User).filter(models.User.client_key == key).first()
        # Claim the anonymous row this browser has been using, so whatever was
        # created before signing up stays with the person who created it.
        # Only if it has no credentials — otherwise registering would be a way
        # to overwrite the password on someone else's account.
        if candidate and not candidate.password_hash:
            user = candidate

    if user is None:
        user = models.User(client_key=f"registered-{secrets.token_urlsafe(16)}", display_name=email)
        db.add(user)

    user.email = email
    user.password_hash = auth.hash_password(body.password)
    if not user.display_name or user.display_name == user.client_key[:12]:
        user.display_name = email

    try:
        db.commit()
    except IntegrityError:
        # someone registered the same email between the check above and here
        db.rollback()
        raise HTTPException(status_code=409, detail="That email is already registered")
    db.refresh(user)

    return schemas.TokenResponse(
        access_token=auth.create_access_token(user),
        user=_serialize_user(user),
    )


@app.post("/api/v1/auth/login", response_model=schemas.TokenResponse)
def login(body: schemas.LoginRequest, db: Session = Depends(get_db)):
    email = body.email.strip().lower()
    user = db.query(models.User).filter(models.User.email == email).first()

    # One message for both "no such email" and "wrong password": saying which
    # one was wrong tells an attacker which emails have accounts here.
    if not user or not user.password_hash or not auth.verify_password(body.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Incorrect email or password")

    return schemas.TokenResponse(
        access_token=auth.create_access_token(user),
        user=_serialize_user(user),
    )


@app.get("/api/v1/auth/me", response_model=schemas.UserResponse)
def read_me(user: models.User = Depends(get_current_user)):
    return _serialize_user(user)


# ── Intake ────────────────────────────────────────────────────────

@app.post("/api/v1/projects/intake", response_model=schemas.ClarityResult)
def submit_idea(body: schemas.IntakeRequest):
    return agent_client.assess_clarity(body)


@app.post("/api/v1/projects/intake/answers", response_model=schemas.ClarityResult)
def submit_answers(body: schemas.ClarityAnswersRequest):
    return agent_client.reassess_clarity(body)


# ── Goals ─────────────────────────────────────────────────────────

@app.post("/api/v1/projects/goals", response_model=schemas.GoalsResponse)
def get_goals(body: schemas.GoalsRequest):
    return agent_client.suggest_goals(body)


# ── Projects ──────────────────────────────────────────────────────

@app.get("/api/v1/projects", response_model=list[schemas.Project])
def list_projects(
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    return [serializers.serialize_project(p) for p in crud.get_all_projects(db, user.id)]


@app.post("/api/v1/projects", response_model=schemas.Project, status_code=201)
def create_project(
    body: schemas.CreateProjectRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    # 1. ask the agent for a plan FIRST — nothing is written until it succeeds.
    # Creating the project row first would leave an orphaned, step-less project
    # behind (and in GET /projects) every time the agent 502s.
    plan_request = schemas.PlanRequest(
        category=body.category,
        description=body.description,
        idea=body.idea,
        goal=body.goal,
        complete_in=body.complete_in,
    )
    plan = agent_client.generate_plan(plan_request)

    # Authentication may already have opened a transaction on this session.
    # Flush helpers obtain IDs; commit once after all writes and serialization.
    decision_ids = []
    try:
        db_project = crud.create_project(db, body, user.id, plan_start=plan_request.plan_start)
        for qa in body.clarifying_answers:
            if qa.answer.strip():
                decision = crud.save_decision(
                    db, db_project.id, f"Q: {qa.question}\nA: {qa.answer.strip()}",
                    commit=False,
                )
                decision_ids.append(decision.id)
        db_steps = crud.create_steps_from_plan(db, db_project.id, plan.steps)
        crud.create_milestones_from_plan(db, db_project.id, plan.milestones, db_steps)
        result = serializers.serialize_project(db_project)
        db.commit()
    except Exception:
        db.rollback()
        raise

    # Schedule embeddings only after the decisions have actually been committed.
    for decision_id in decision_ids:
        background_tasks.add_task(_embed_decision_in_background, decision_id)
    return result


@app.patch("/api/v1/projects/{project_id}", response_model=schemas.Project)
def update_project(
    project_id: int,
    body: schemas.UpdateProjectRequest,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    project = crud.update_project(db, project_id, body, user.id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    return serializers.serialize_project(project)


@app.get("/api/v1/projects/{project_id}", response_model=schemas.Project)
def get_project(
    project_id: int,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    db_project = crud.get_project(db, project_id, user.id)
    if not db_project:
        raise HTTPException(status_code=404, detail="Project not found")
    return serializers.serialize_project(db_project)


@app.get("/api/v1/projects/{project_id}/decisions", response_model=list[schemas.Decision])
def list_decisions(
    project_id: int,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    # the decisions themselves are not owned, the project is — so prove ownership
    # of the project before handing any of them over
    if not crud.get_project(db, project_id, user.id):
        raise HTTPException(status_code=404, detail="Project not found")
    return [serializers.serialize_decision(d) for d in crud.get_decisions(db, project_id)]


# ── Internal (agent-only) ─────────────────────────────────────────
# These routes hand out project data with no user scoping, so they are meant to be
# reachable only by the agent service. They live on the same app as the public API,
# which means "not routed to the internet" is not something we can assume.

def require_internal_token(x_internal_token: str | None = Header(default=None)) -> None:
    if not INTERNAL_API_TOKEN:
        # not configured: startup already logged a warning — see lifespan()
        return
    # compare_digest, not ==, so a wrong token can't be recovered byte by byte
    # from how long the comparison took
    if not x_internal_token or not secrets.compare_digest(x_internal_token, INTERNAL_API_TOKEN):
        raise HTTPException(status_code=403, detail="Invalid or missing internal token")


@app.get(
    "/internal/steps/{step_id}",
    response_model=schemas.Step,
    dependencies=[Depends(require_internal_token)],
)
def get_step(step_id: int, project_id: int, db: Session = Depends(get_db)):
    step = crud.get_step(db, step_id, project_id)
    if not step:
        raise HTTPException(status_code=404, detail="Step not found")
    return serializers.serialize_step(step)

@app.get(
    "/internal/milestones",
    response_model=list[schemas.Milestone],
    dependencies=[Depends(require_internal_token)],
)
def get_milestones(project_id: int, db: Session = Depends(get_db)):
    milestones = crud.get_milestones(db, project_id)
    return [serializers.serialize_milestone(m) for m in milestones]


@app.get(
    "/internal/decisions/search",
    response_model=list[schemas.DecisionSearchHit],
    dependencies=[Depends(require_internal_token)],
)
def search_decisions(
    project_id: int,
    query: str,
    limit: int = 5,
    min_score: float = DECISION_SEARCH_MIN_SCORE,
    db: Session = Depends(get_db),
):
    if engine.dialect.name != "postgresql":
        logger.info(
            "skipping decision search on %s dialect (pgvector required)", engine.dialect.name
        )
        return []

    project_exists = db.query(models.Project.id).filter(models.Project.id == project_id).first()
    if not project_exists:
        raise HTTPException(status_code=404, detail="Project not found")

    try:
        query_embedding = agent_client.embed_text(query)
    except Exception:
        logger.exception("failed to embed decision search query for project %s", project_id)
        raise HTTPException(status_code=502, detail="Failed to embed search query")

    hits = crud.search_decisions(db, project_id, query_embedding, limit, min_score)
    return [serializers.serialize_decision_hit(d, distance) for d, distance in hits]


@app.patch("/api/v1/steps/{step_id}", response_model=schemas.Step)
def update_step(
    step_id: int,
    body: schemas.UpdateStepRequest,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    step = crud.update_step(db, step_id, body, user.id)
    if not step:
        raise HTTPException(status_code=404, detail="Step not found")
    return serializers.serialize_step(step)


@app.patch("/api/v1/milestones/{milestone_id}", response_model=schemas.Milestone)
def update_milestone(
    milestone_id: int,
    body: schemas.UpdateMilestoneRequest,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    milestone = crud.update_milestone(db, milestone_id, body, user.id)
    if not milestone:
        raise HTTPException(status_code=404, detail="Milestone not found")
    return serializers.serialize_milestone(milestone)


@app.get("/api/v1/steps/{step_id}/tasks", response_model=list[schemas.Task])
def get_tasks(
    step_id: int,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    # ownership first: the early return below hands back existing tasks without
    # ever loading the step, so checking any later would let someone else's
    # already-generated tasks straight out
    step = crud.get_owned_step(db, step_id, user.id)
    if not step:
        raise HTTPException(status_code=404, detail="Step not found")

    # lazy generation: if no tasks exist yet, ask the agent to generate them
    existing = crud.get_tasks_for_step(db, step_id)
    if existing:
        return [serializers.serialize_task(t) for t in existing]

    step_plan = schemas.StepPlan(
        title=step.title,
        description=step.description or "",
        order_index=step.order_index,
        intended_start=step.intended_start or "",
        intended_end=step.intended_end or "",
        depends_on=[],
    )
    subtasks = agent_client.generate_tasks(
        step_plan, step.project.idea,
        project_goal=step.project.goal or "",
        decisions=[d.content for d in sorted(crud.get_decisions(db, step.project_id), key=lambda d: d.id)],
    )
    try:
        db_tasks = crud.create_tasks_for_step(db, step_id, subtasks)
    except IntegrityError:
        # a concurrent request generated tasks for this step first (uq_tasks_step_order);
        # its set is just as valid as ours, so drop ours and return the one that landed
        db.rollback()
        existing = crud.get_tasks_for_step(db, step_id)
        if not existing:
            raise
        return [serializers.serialize_task(t) for t in existing]
    return [serializers.serialize_task(t) for t in db_tasks]


@app.patch("/api/v1/tasks/{task_id}", response_model=schemas.Task)
def update_task(
    task_id: int,
    body: schemas.UpdateTaskRequest,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    task = crud.update_task(db, task_id, body, user.id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    return serializers.serialize_task(task)


# ── Chat ──────────────────────────────────────────────────────────

@app.post("/api/v1/chat/sessions", response_model=schemas.ChatSession)
def open_session(
    body: schemas.OpenSessionRequest,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    # the project id comes from the request body here, not the path — check it
    # before creating anything, or opening a session would be a way to attach a
    # conversation to someone else's project
    if not crud.get_project(db, body.project_id, user.id):
        raise HTTPException(status_code=404, detail="Project not found")
    session = crud.get_or_create_session(db, body)
    return serializers.serialize_session(session)


@app.post("/api/v1/chat/sessions/{session_id}/messages")
def send_message(
    session_id: int,
    body: schemas.SendMessageRequest,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    session = crud.get_owned_session(db, session_id, user.id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    from app.chat_requests import claim, remember
    request_id = body.request_id
    if request_id is not None:
        if not request_id or len(request_id) > 64:
            raise HTTPException(422, 'Request ID must contain 1 to 64 characters.')
        replay = claim(session_id, request_id, body.content)
        if replay is not None:
            return replay

    def track_response(response):
        return remember(response, session_id, request_id) if request_id else response

    # save user message
    crud.save_message(db, session_id, "user", body.content)

    # rolling summarization runs after the response — see _summarize_in_background
    background.add_task(_summarize_in_background, session_id)

    # reload session for the chat context below
    session = crud.get_session(db, session_id)

    if USE_MOCK_AGENT:
        def mock_stream():
            words = ["I", " understand", " your", " request", ".",
                     " Let", " me", " help", " you", " move", " forward", "."]
            full_response = ""
            for word in words:
                full_response += word
                yield f"data: {json.dumps({'content': word})}\n\n"
            crud.save_message(db, session_id, "assistant", full_response)
            yield "data: [DONE]\n\n"
        return track_response(StreamingResponse(mock_stream(), media_type="text/event-stream"))

    # real agent call — assemble context then stream
    project = session.project

    def step_context(s) -> dict:
        return {
            "id": str(s.id),
            "title": s.title,
            "description": s.description or "",
            "status": s.status,
            "intended_start": s.intended_start,
            "intended_end": s.intended_end,
        }

    focused_step_model = None
    if session.scope_type == "step" and session.scope_step_id:
        focused_step_model = next(
            (s for s in project.steps if s.id == session.scope_step_id), None
        )

    focused_step = None
    if focused_step_model:
        focused_step = {
            **step_context(focused_step_model),
            "tasks": [
                {"title": t.title, "detail": t.detail or "", "status": t.status}
                for t in sorted(focused_step_model.tasks, key=lambda task: (task.order_index, task.id))
            ],
        }

    prior_steps = []
    if focused_step_model:
        sessions_by_step = {
            s.scope_step_id: s for s in crud.get_step_chat_sessions(db, project.id)
        }
        for s in sorted(project.steps, key=lambda x: x.order_index):
            if s.order_index >= focused_step_model.order_index:
                continue
            prior_session = sessions_by_step.get(s.id)
            if not prior_session:
                continue
            if prior_session.summary:
                content = prior_session.summary
            elif prior_session.messages:
                # short conversation, never hit the summarization trigger yet
                content = " ".join(m.content for m in prior_session.messages)[:800]
            else:
                continue
            prior_steps.append({"title": s.title, "summary": content})
    native_turns = crud.get_recent_native_turns(db, session_id)
    chat_request = {
        "session_id": str(session_id),
        "project_id": str(project.id),
        "scope_type": session.scope_type,
        "focused_step": focused_step,
        "project_context": {
            "idea": project.idea,
            "goal": project.goal or "",
            "steps": [step_context(s) for s in project.steps],
        },
        "prior_steps": prior_steps,
        "history": [
            {"role": m.role, "content": m.content}
            for m in session.messages[:-1][-10:]  # last 10 messages, excluding the one just saved above
        ],
        "new_message": body.content,
            "native_turns": [
            {
                "id": turn.id,
                "format_version": turn.format_version,
                "messages_json": turn.messages_json,
            }
            for turn in native_turns
        ],
    }

    if session.summary:
        chat_request["summary"] = session.summary

    # tolerant to markdown emphasis, bullets, and casing around the "DECISION:" marker
    from app.chat_stream import DECISION_RE, DecisionLineFilter

    decision_re = DECISION_RE

    def is_decision_line(text: str) -> bool:
        return bool(decision_re.match(text.strip()))

    project_id = project.id
    native_request_id = request_id or uuid4().hex
    def persist_turn(visible_response: str, full_response: str, messages_json: str) -> bool:
        """Save the answer, decisions, and native history together."""
        if not visible_response.strip():
            raise ValueError("Agent completed without a visible answer")
        decoded = json.loads(messages_json)
        if not isinstance(decoded, list) or not decoded:
            raise ValueError("Native history must contain a non-empty list")
        decision_ids: list[int] = []
        with session_scope() as own_db:
            crud.save_message(own_db, session_id, "assistant", visible_response.strip(), commit=False)
            for line in full_response.split("\n"):
                stripped = line.strip()
                if is_decision_line(stripped):
                    content = decision_re.sub("", stripped).strip()
                    if content:
                        decision = crud.save_decision(own_db, project_id, content, commit= False)
                        decision_ids.append(decision.id)
            crud.save_native_turn(own_db, session_id, native_request_id, messages_json)
            own_db.commit()
        for decision_id in decision_ids:
            background.add_task(
                _embed_decision_in_background,
                decision_id
            )
        return bool(decision_ids)

    def real_stream():
        full_response = ""      # raw model output, including any DECISION lines
        visible_response = ""   # what the user actually sees / what gets persisted as the message
        decision_filter = DecisionLineFilter()
        completed = False
        native_messages_json: str | None = None
        # a long answer can take well over httpx's 5s default before the first token
        # arrives; without this the stream dies mid-sentence on slow turns
        timeout = httpx.Timeout(180.0, connect=10.0)
        try:
            with httpx.stream("POST", f"{AGENT_URL}/agent/chat", json=chat_request, timeout=timeout) as r:
                r.raise_for_status()
                for line in r.iter_lines():
                    if line.startswith("data: "):
                        payload = line[6:]
                        if payload == "[DONE]":
                            completed = True
                            break
                        try:
                            event = json.loads(payload)
                            if event.get("error"):
                                yield f"data: {json.dumps({'error': event['error']})}\n\n"
                                return
                            if event.get("type") == "native_turn":
                                if(native_messages_json is not None or event.get("format_version") != 1 or not isinstance(event.get("messages_json"), str)):
                                    yield (
                                        'data: {"error":"The agent returned invalid native history."}'
                                        "\n\n"
                                    )
                                    return
                                native_messages_json = event["messages_json"]
                                continue
                            if event.get("type") in {"tool_start","tool_end"}:
                                yield f"data: {json.dumps(event)}\n\n"
                                continue
                            token = event.get("content", "")
                        except json.JSONDecodeError:
                            token = payload
                        if not token:
                            continue
                        full_response += token
                        visible = decision_filter.feed(token)
                        if visible:
                            visible_response += visible
                            yield f"data: {json.dumps({'content': visible})}\n\n"

                if not completed:
                    yield f"data: {json.dumps({'error': 'Chat was interrupted. Please try again.'})}\n\n"
                    return
                if native_messages_json is None:
                    yield (
                        'data: {"error":"The agent completed without native history. '
                        'Please check that both services are updated."}'
                        "\n\n"
                    )
                    return
                tail = decision_filter.finish()
                if tail:
                    visible_response += tail
                    yield f"data: {json.dumps({'content': tail})}\n\n"
        except httpx.HTTPError:
            yield f"data: {json.dumps({'error': 'The AI agent could not complete the reply. Please try again.'})}\n\n"
            return

        try:
            decision_saved = persist_turn(visible_response, full_response, native_messages_json)
        except Exception:
            logger.exception("failed to persist assistant turn for session %s", session_id)
            yield f"data: {json.dumps({'error': 'Could not save the reply. Please reload the chat.'})}\n\n"
            return

        # only reached on a clean finish — a disconnected client cannot be yielded to
        if decision_saved:
            yield f"data: {json.dumps({'decision': True})}\n\n"

        yield "data: [DONE]\n\n"

    return track_response(StreamingResponse(
        real_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    ))


def _maybe_summarize(db: Session, session_id: int) -> None:
    session = crud.get_session(db, session_id)
    if not session:
        return
        
    msg_count = crud.get_len_message(db, session_id)
    if msg_count < CHAT_SUMMARY_TRIGGER:
        return
    # decide if re-summarization is due
    need_summary = False
    if session.summary is None:
        need_summary = True
    elif (
        session.summary_message_count is not None
        and msg_count - session.summary_message_count >= CHAT_SUMMARY_KEEP + CHAT_SUMMARY_RE_EVERY
    ):
        need_summary = True
    if not need_summary:
        return
    # messages to summarize: all except the last KEEP
    to_summarize_count = msg_count - CHAT_SUMMARY_KEEP
    # nothing to summarize (can happen if TRIGGER <= KEEP) — don't burn an LLM call
    if to_summarize_count <= 0:
        return

    # if we already have a summary, only send the new old messages
    start_idx = session.summary_message_count or 0
    old_messages = crud.get_messages_range(db, session_id, start_idx, to_summarize_count)
    # always include the first message — it carries the project context and initial task setup
    if start_idx > 0:
        first_message = crud.get_first_message(db, session_id)
        if first_message:
            old_messages.insert(0, first_message)

    logger.info(
        "summarizing session %s: %s messages, bookmark -> %s",
        session_id, len(old_messages), to_summarize_count,
    )

    try:
        new_summary = agent_client.summarize_chat(
            messages=[{"role": m.role, "content": m.content} for m in old_messages],
            existing_summary=session.summary,
        )
        crud.update_session_summary(db, session_id, new_summary, to_summarize_count)
    except Exception:
        # summarization failure is non-fatal — chat must keep working
        logger.exception("summarization call failed for session %s", session_id)



def _summarize_in_background(session_id: int) -> None:
    """Run rolling summarization outside the request/response cycle.

    Opens its own DB session — the request's session is already closed
    by the time background tasks run.
    """

    try:
        with session_scope() as db:
            _maybe_summarize(db, session_id)
    except Exception:
        logger.exception("background summarization failed for session %s", session_id)


def _embed_decision_in_background(decision_id: int) -> None:
    """Fill in Decision.embedding outside the request/response cycle.

    Runs after the decision row is already saved, so saving never blocks
    on a Gemini round-trip. Opens its own DB session — the request's
    session is already closed by the time background tasks run.
    """

    try:
        if engine.dialect.name != "postgresql":
            logger.info(
                "skipping decision %s embedding: pgvector requires postgresql (dialect=%s)",
                decision_id, engine.dialect.name,
            )
            return
        with session_scope() as db:
            decision = crud.get_decision(db, decision_id)
            if not decision:
                return
            embedding = agent_client.embed_text(decision.content)
            crud.update_decision_embedding(db, decision_id, embedding)
    except Exception:
        # embedding failure is non-fatal — the decision itself is already saved
        logger.exception("embedding call failed for decision %s", decision_id)

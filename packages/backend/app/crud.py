# packages/backend/app/crud.py

from datetime import date, datetime, timezone
from sqlalchemy.orm import Session
from sqlalchemy.orm import selectinload
from sqlalchemy import func
from app import models
from app import schemas


# ── Projects ─────────────────────────────────────────────────────

def create_project(
    db: Session, body: schemas.CreateProjectRequest, user_id: int, *, plan_start: date
) -> models.Project:
    # numbered per owner, so the first project someone creates is "Project 1"
    # for them regardless of how many other people's projects already exist
    count = db.query(models.Project).filter(models.Project.user_id == user_id).count()
    project = models.Project(
        user_id=user_id,
        title=f"Project {count + 1}",
        category=body.category,
        description=body.description,
        idea=body.idea,
        goal=body.goal,
        plan_start=plan_start,
        complete_in=body.complete_in,
        status="active",
    )
    db.add(project)
    # Project creation commits once after saving the entire plan.
    db.flush()
    return project


def get_project(db: Session, project_id: int, user_id: int) -> models.Project | None:
    # user_id is part of the lookup, not a check afterwards: someone else's project
    # must be indistinguishable from one that does not exist
    return (
        db.query(models.Project)
        .filter(models.Project.id == project_id, models.Project.user_id == user_id)
        .options(
            selectinload(models.Project.steps).selectinload(models.Step.tasks),
            selectinload(models.Project.steps).selectinload(models.Step.dependencies),
            selectinload(models.Project.milestones),
        )
        .first()
    )


def get_all_projects(db: Session, user_id: int) -> list[models.Project]:
    return (
        db.query(models.Project)
        .filter(models.Project.user_id == user_id)
        .options(
            selectinload(models.Project.steps).selectinload(models.Step.tasks),
            selectinload(models.Project.steps).selectinload(models.Step.dependencies),
            selectinload(models.Project.milestones),
        )
        .order_by(models.Project.id)
        .all()
    )


def update_project(
    db: Session,
    project_id: int,
    body: schemas.UpdateProjectRequest,
    user_id: int,
) -> models.Project | None:
    project = (
        db.query(models.Project)
        .filter(models.Project.id == project_id, models.Project.user_id == user_id)
        .options(
            selectinload(models.Project.steps).selectinload(models.Step.tasks),
            selectinload(models.Project.steps).selectinload(models.Step.dependencies),
            selectinload(models.Project.milestones),
        )
        .first()
    )
    if not project:
        return None
    if body.status is not None:
        project.status = body.status
    db.commit()
    return project


# ── Steps ─────────────────────────────────────────────────────────

def create_steps_from_plan(
    db: Session,
    project_id: int,
    steps: list[schemas.StepPlan],   # comes from the agent
) -> list[models.Step]:

    # first pass: create all step rows (no dependencies yet)
    db_steps = []
    for s in steps:
        db_step = models.Step(
            project_id=project_id,
            title=s.title,
            description=s.description,
            order_index=s.order_index,
            intended_start=s.intended_start,
            intended_end=s.intended_end,
            status="todo",
        )
        db.add(db_step)
        db_steps.append(db_step)

    db.flush()

    # second pass: wire up dependencies now that all steps have real ids
    # agent uses order_index to refer to steps; we need real db ids
    order_to_id = {s.order_index: db_steps[i].id for i, s in enumerate(steps)}

    for i, s in enumerate(steps):
        for dep_order in s.depends_on:
            dep_id = order_to_id.get(dep_order)
            if dep_id:
                db.add(models.StepDependency(
                    step_id=db_steps[i].id,
                    depends_on_step_id=dep_id,
                ))

    db.flush()
    return db_steps

def get_owned_step(db: Session, step_id: int, user_id: int) -> models.Step | None:
    """A step, but only if the caller owns the project it belongs to.

    Steps carry no user_id of their own — ownership lives one table up, on the
    project. The join walks Step -> Project so a single query answers both
    "does this step exist" and "is it theirs", and someone else's step comes
    back as None, indistinguishable from one that never existed.
    """
    return (
        db.query(models.Step)
        .join(models.Project, models.Step.project_id == models.Project.id)
        .filter(models.Step.id == step_id, models.Project.user_id == user_id)
        .options(
            selectinload(models.Step.tasks),
            selectinload(models.Step.dependencies),
            selectinload(models.Step.milestone),
        )
        .first()
    )


def get_step(db: Session, step_id: int, project_id: int) -> models.Step | None:
    # Service authentication does not replace project scoping.
    step = (db.query(models.Step)
            .filter(models.Step.id == step_id, models.Step.project_id == project_id)
            .options(
                selectinload(models.Step.tasks),
                selectinload(models.Step.dependencies),
                selectinload(models.Step.milestone)
            )
            .first()
            )
    if not step:
        return None
    return step

# ── Milestones ────────────────────────────────────────────────────

def create_milestones_from_plan(
    db: Session,
    project_id: int,
    milestones: list[schemas.MilestonePlan],
    db_steps: list[models.Step],      # the steps we just created
) -> list[models.Milestone]:

    # agent uses after_step_index to refer to steps
    order_to_db_step = {s.order_index: db_steps[i] for i, s in enumerate(db_steps)}

    db_milestones = []
    for m in milestones:
        db_step = order_to_db_step.get(m.after_step_index)
        db_milestone = models.Milestone(
            project_id=project_id,
            title=m.title,
            step_id=db_step.id if db_step else None,
        )
        db.add(db_milestone)
        db_milestones.append(db_milestone)

    db.flush()
    return db_milestones

def get_milestones(db: Session, project_id: int) -> list[models.Milestone]:
    return db.query(models.Milestone).filter(models.Milestone.project_id == project_id).all()


def update_milestone(
    db: Session,
    milestone_id: int,
    body: schemas.UpdateMilestoneRequest,
    user_id: int,
) -> models.Milestone | None:
    milestone = (
        db.query(models.Milestone)
        .join(models.Project, models.Milestone.project_id == models.Project.id)
        .filter(models.Milestone.id == milestone_id, models.Project.user_id == user_id)
        .first()
    )
    if not milestone:
        return None
    if body.achieved is not None:
        milestone.achieved_at = datetime.now(timezone.utc) if body.achieved else None
    db.commit()
    db.refresh(milestone)
    return milestone


# ── Tasks ─────────────────────────────────────────────────────────

def create_tasks_for_step(
    db: Session,
    step_id: int,
    tasks: list[schemas.SubTask],    # comes from the agent
) -> list[models.Task]:

    db_tasks = []
    for i, t in enumerate(tasks):
        db_task = models.Task(
            step_id=step_id,
            title=t.title,
            detail=t.detail,
            status="todo",
            order_index=i,
        )
        db.add(db_task)
        db_tasks.append(db_task)

    db.commit()
    return db_tasks


def update_step(
    db: Session,
    step_id: int,
    body: schemas.UpdateStepRequest,
    user_id: int,
) -> models.Step | None:
    step = (
        db.query(models.Step)
        .join(models.Project, models.Step.project_id == models.Project.id)
        .filter(models.Step.id == step_id, models.Project.user_id == user_id)
        .first()
    )
    if not step:
        return None
    if body.status is not None:
        step.status = body.status
        _set_step_milestones(db, step.id, body.status == "done")
    db.commit()
    db.refresh(step)
    return step


def get_tasks_for_step(db: Session, step_id: int) -> list[models.Task]:
    return (
        db.query(models.Task)
        .filter(models.Task.step_id == step_id)
        .order_by(models.Task.order_index)
        .all()
    )


def update_task(
    db: Session,
    task_id: int,
    body: schemas.UpdateTaskRequest,
    user_id: int,
) -> models.Task | None:
    # two joins: a task's owner is two tables away (Task -> Step -> Project)
    task = (
        db.query(models.Task)
        .join(models.Step, models.Task.step_id == models.Step.id)
        .join(models.Project, models.Step.project_id == models.Project.id)
        .filter(models.Task.id == task_id, models.Project.user_id == user_id)
        .first()
    )
    if not task:
        return None
    if body.status is not None and body.status != task.status:
        task.status = body.status
        # Flush before querying siblings: this session has autoflush disabled.
        db.flush()
        tasks = get_tasks_for_step(db, task.step_id)
        all_done = bool(tasks) and all(t.status == "done" for t in tasks)
        if not all_done and task.step.status == "done":
            task.step.status = "in_progress"
        _set_step_milestones(db, task.step_id, all_done)
    if body.title is not None:
        task.title = body.title
    db.commit()
    db.refresh(task)
    return task


def _set_step_milestones(db: Session, step_id: int, achieved: bool) -> None:
    """Stage milestone changes in the caller's task/step transaction."""
    for milestone in db.query(models.Milestone).filter(models.Milestone.step_id == step_id).all():
        if achieved:
            milestone.achieved_at = milestone.achieved_at or datetime.now(timezone.utc)
        else:
            milestone.achieved_at = None


# ── Chat ──────────────────────────────────────────────────────────

def get_or_create_session(
    db: Session,
    body: schemas.OpenSessionRequest,
) -> models.ChatSession:

    # if a session already exists for this project+scope, return it
    query = db.query(models.ChatSession).filter(
        models.ChatSession.project_id == body.project_id,
        models.ChatSession.scope_type == body.scope_type,
        models.ChatSession.scope_step_id == body.scope_step_id,
    )
    existing = query.first()
    if existing:
        return existing

    session = models.ChatSession(
        project_id=body.project_id,
        scope_type=body.scope_type,
        scope_step_id=body.scope_step_id,
    )
    db.add(session)
    db.commit()
    db.refresh(session)
    return session


def get_session(db: Session, session_id: int) -> models.ChatSession | None:
    # unscoped: also called from the summarization background task, which runs
    # with no request and therefore no user — routes must use get_owned_session
    return db.query(models.ChatSession).filter(
        models.ChatSession.id == session_id
    ).first()


def get_owned_session(db: Session, session_id: int, user_id: int) -> models.ChatSession | None:
    return (
        db.query(models.ChatSession)
        .join(models.Project, models.ChatSession.project_id == models.Project.id)
        .filter(models.ChatSession.id == session_id, models.Project.user_id == user_id)
        .first()
    )


def save_message(
    db: Session,
    session_id: int,
    role: str,
    content: str,
    *,
    commit: bool = True,
) -> models.ChatMessage:

    msg = models.ChatMessage(
        session_id=session_id,
        role=role,
        content=content,
    )
    db.add(msg)
    if commit:
        db.commit()
        db.refresh(msg)
    else:
        db.flush()
    return msg

def save_native_turn(
    db: Session,
    session_id: int,
    request_id: str,
    messages_json: str,
) -> models.NativeChatTurn:
    turn = models.NativeChatTurn(
        session_id=session_id,
        request_id=request_id,
        messages_json=messages_json,
        format_version=1,
    )
    db.add(turn)
    db.flush()
    return turn

def get_recent_native_turns(
    db: Session,
    session_id: int,
    *,
    limit: int = 20,
) -> list[models.NativeChatTurn]:
    """Read recent completed turns for an already-authorized session."""
    if limit < 1:
        raise ValueError("limit must be positive")
    turns = (
        db.query(models.NativeChatTurn)
        .filter(models.NativeChatTurn.session_id == session_id)
        .order_by(models.NativeChatTurn.id.desc())
        .limit(limit)
        .all()
    )
    return list(reversed(turns))

def save_decision(db: Session, project_id: int, content: str, *, commit: bool = True) -> models.Decision:
    decision = models.Decision(project_id=project_id, content=content)
    db.add(decision)
    if commit:
        db.commit()
    else:
        db.flush()
    return decision


def get_decisions(db: Session, project_id: int) -> list[models.Decision]:
    return db.query(models.Decision).filter(
        models.Decision.project_id == project_id
    ).all()


def get_decision(db: Session, decision_id: int) -> models.Decision | None:
    return db.query(models.Decision).filter(
        models.Decision.id == decision_id
    ).first()


def update_decision_embedding(
    db: Session,
    decision_id: int,
    embedding: list[float],
) -> models.Decision | None:
    decision = db.query(models.Decision).filter(
        models.Decision.id == decision_id
    ).first()
    if not decision:
        return None
    decision.embedding = embedding
    db.commit()
    db.refresh(decision)
    return decision


def search_decisions(
    db: Session,
    project_id: int,
    query_embedding: list[float],
    limit: int,
    min_score: float,
) -> list[tuple[models.Decision, float]]:
    """Cosine-similarity search over a project's embedded decisions.

    Returns (decision, cosine_distance).
    """
    distance = models.Decision.embedding.cosine_distance(query_embedding)
    rows = (
        db.query(models.Decision, distance.label("distance"))
        .filter(
            models.Decision.project_id == project_id,
            models.Decision.embedding.isnot(None),
            distance <= (1.0 - min_score),
        )
        .order_by(distance)
        .limit(limit)
        .all()
    )
    return [(d, dist) for d, dist in rows]


def get_step_chat_sessions(db: Session, project_id: int) -> list[models.ChatSession]:
    return (
        db.query(models.ChatSession)
        .options(selectinload(models.ChatSession.messages))
        .filter(
            models.ChatSession.project_id == project_id,
            models.ChatSession.scope_type == "step",
        )
        .all()
    )


def update_session_summary(
    db: Session,
    session_id: int,
    summary: str,
    message_count: int,
) -> models.ChatSession | None:
    session = db.query(models.ChatSession).filter(
        models.ChatSession.id == session_id
    ).first()
    if not session:
        return None

    # background tasks can finish out of order — never move the bookmark backwards,
    # or _maybe_summarize will re-summarize the same messages on every turn
    if (
        session.summary_message_count is not None
        and message_count <= session.summary_message_count
    ):
        return session
    
    session.summary = summary
    session.summary_message_count = message_count
    db.commit()
    db.refresh(session)
    return session

def get_len_message(db: Session, session_id: int):
    return (
        db.query(func.count(models.ChatMessage.id))
        .filter(models.ChatMessage.session_id == session_id)
        .scalar()
    )


def get_messages_range(
    db: Session,
    session_id: int,
    start: int,
    stop: int,
) -> list[models.ChatMessage]:
    limit = max(0, stop - start)
    if limit == 0:
        return []
    return (
        db.query(models.ChatMessage)
        .filter(models.ChatMessage.session_id == session_id)
        .order_by(models.ChatMessage.id)
        .offset(start)
        .limit(limit)
        .all()
    )


def get_first_message(db: Session, session_id: int) -> models.ChatMessage | None:
    return (
        db.query(models.ChatMessage)
        .filter(models.ChatMessage.session_id == session_id)
        .order_by(models.ChatMessage.id)
        .first()
    )

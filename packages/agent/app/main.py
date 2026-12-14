import json
import logging

from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse

# uvicorn's default LOGGING_CONFIG only attaches handlers to its own "uvicorn"/
# "uvicorn.error"/"uvicorn.access" loggers, never the root logger — so app-level
# loggers (e.g. app.react) propagate up and find nothing to actually emit
# through, and INFO records get silently dropped. This gives the root logger a
# real handler so every module's logger.info(...) actually reaches stdout.
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

from app.config import (
    CLARITY_THRESHOLD,
    CHAT_HISTORY_ESTIMATED_TOKEN_BUDGET,
)
from app.history import select_recent_history
from app.llm import embed_text, json_call
from app.prompts import (
    build_chat_prompt,
    build_clarity_answers_prompt,
    build_clarity_prompt,
    build_goals_prompt,
    build_plan_prompt,
    build_summary_prompt,
    build_tasks_prompt,
)
from app.react import ChatDeps, build_agent, to_pydantic_history, stream_chat
from app.schemas import (
    ChatRequest,
    ClarityAnswersRequest,
    ClarityRequest,
    ClarityResponse,
    ClarifyingQuestion,
    EmbedRequest,
    EmbedResponse,
    GenerateTasksRequest,
    GenerateTasksResponse,
    GoalsRequest,
    GoalsResponse,
    PlanRequest,
    PlanResponse,
    SummaryRequest,
    SummaryResponse,
)

app = FastAPI(title="Zero to One Agent API", version="0.1.0")


def _normalize_clarity(
    response: ClarityResponse,
    *,
    enriched_idea: str | None,
) -> ClarityResponse:
    clarity_score = min(1.0, max(0.0, response.clarity_score))
    needs = clarity_score < CLARITY_THRESHOLD
    questions = response.clarifying_questions[:3]
    # If the score is low but the model returned no questions, add a fallback
    if needs and not questions:
        questions = [ClarifyingQuestion(question="Could you describe your target users and the core problem you're solving?")]
    return response.model_copy(
        update={
            "clarity_score": clarity_score,
            "needs_clarification": needs,
            "clarifying_questions": questions,
            "enriched_idea": enriched_idea,
        }
    )


@app.post("/agent/clarity", response_model=ClarityResponse)
def assess_clarity(body: ClarityRequest):
    response = json_call(
        build_clarity_prompt(body),
        ClarityResponse,
    )
    return _normalize_clarity(response, enriched_idea=None)

@app.post("/agent/clarity/answers", response_model=ClarityResponse)
def reassess_clarity(body: ClarityAnswersRequest):
    qa_lines = "\n".join(f"{pair.question} {pair.answer}" for pair in body.answers)
    enriched_idea = f"{body.idea}\n{qa_lines}"
    response = json_call(
        build_clarity_answers_prompt(body, enriched_idea),
        ClarityResponse,
    )
    return _normalize_clarity(response, enriched_idea=enriched_idea)

@app.post("/agent/goals", response_model=GoalsResponse)
def suggest_goals(body: GoalsRequest):
    return json_call(build_goals_prompt(body), GoalsResponse)

@app.post("/agent/plan", response_model=PlanResponse)
def generate_plan(body: PlanRequest):
    plan = json_call(build_plan_prompt(body), PlanResponse)
    try:
        plan.validate_window(body.complete_in, body.plan_start)
    except ValueError as exc:
        raise HTTPException(502, "The plan exceeds the selected time window. Please generate it again.") from exc
    return plan


@app.post("/agent/tasks", response_model=GenerateTasksResponse)
def generate_tasks(body: GenerateTasksRequest):
    return json_call(build_tasks_prompt(body), GenerateTasksResponse)

@app.post("/agent/chat")
def chat(body: ChatRequest):
    chat_prompt = build_chat_prompt(body)
    agent = build_agent(chat_prompt.system_instruction)
    deps = ChatDeps(project_id=body.project_id)
    if body.native_turns:
        try:
            history = select_recent_history(
                [turn.messages_json for turn in body.native_turns],
                max_estimated_tokens=CHAT_HISTORY_ESTIMATED_TOKEN_BUDGET,
            )
        except ValueError as exc:
            raise HTTPException(
                status_code=502,
                detail="Saved chat history could not be restored.",
            ) from exc
    else:
        # Compatibility for conversations without saved native turns.
        history = to_pydantic_history(body.history)
    async def event_generator():
        try:
            async for event in stream_chat(
                agent,
                body.new_message,
                deps,
                history,
            ):
                yield f"data: {json.dumps(event)}\n\n"
        except HTTPException as exc:
            yield f"data: {json.dumps({'error': exc.detail})}\n\n"
            return

        yield "data: [DONE]\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@app.post("/agent/chat/summary", response_model=SummaryResponse)
def summarize_chat(body: SummaryRequest):
    messages = [m.model_dump(mode="json") for m in body.messages]
    return json_call(
        build_summary_prompt(messages, body.existing_summary),
        SummaryResponse,
    )


@app.post("/agent/embed", response_model=EmbedResponse)
def embed(body: EmbedRequest):
    return EmbedResponse(embedding=embed_text(body.text))

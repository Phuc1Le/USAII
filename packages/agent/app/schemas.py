# packages/agent/app/schemas.py

from pydantic import BaseModel
from typing import Literal
from datetime import date, timedelta
from pydantic import model_validator, Field

# ── /agent/clarity ───────────────────────────────────────────────

class ClarityRequest(BaseModel):
    category: str
    description: str
    idea: str

class ClarifyingQuestion(BaseModel):
    question: str

class ClarityResponse(BaseModel):
    clarity_score: float
    needs_clarification: bool
    clarifying_questions: list[ClarifyingQuestion]
    enriched_idea: str | None = None   # ← add this

# ── /agent/clarity/answers ───────────────────────────────────────

class QAPair(BaseModel):
    question: str
    answer: str

class ClarityAnswersRequest(BaseModel):
    category: str
    idea: str
    previous_score: float
    answers: list[QAPair]  # ALL clarifying Q&A pairs accumulated across every round so far — not just the latest round

# response is ClarityResponse again (re-scored)

# ── /agent/goals ─────────────────────────────────────────────────

class GoalsRequest(BaseModel):
    category: str
    description: str
    idea: str

class Goal(BaseModel):
    title: str
    description: str
    complete_in: int = Field(ge=1)

class GoalsResponse(BaseModel):
    goals: list[Goal]

# ── /agent/plan ──────────────────────────────────────────────────

class PlanRequest(BaseModel):
    category: str | None = None
    description: str | None = None
    idea: str
    goal: str
    complete_in: int = Field(ge=1)
    plan_start: date = Field(default_factory=date.today)

class StepPlan(BaseModel):
    title: str
    description: str
    order_index: int
    intended_start: str           # "YYYY-MM-DD"
    intended_end: str             # "YYYY-MM-DD"
    depends_on: list[int]         # order_index values

class MilestonePlan(BaseModel):
    title: str
    after_step_index: int

class MilestoneContext(BaseModel):
    title: str
    achieved_at: str | None

class PlanResponse(BaseModel):
    steps: list[StepPlan]
    milestones: list[MilestonePlan]

    @model_validator(mode="after")
    def validate_plan(self):
        if not self.steps:
            raise ValueError("Plan must contain at least one step")
        indices = [step.order_index for step in self.steps]
        if len(set(indices)) != len(indices) or any(index < 1 for index in indices):
            raise ValueError("Step indices must be unique positive integers")
        for step in self.steps:
            if not step.title.strip():
                raise ValueError("Step titles must not be blank")
            start = date.fromisoformat(step.intended_start)
            end = date.fromisoformat(step.intended_end)
            if start.isoformat() != step.intended_start or end.isoformat() != step.intended_end or end < start:
                raise ValueError("Step dates must be YYYY-MM-DD with end on or after start")
            if len(set(step.depends_on)) != len(step.depends_on):
                raise ValueError("Dependencies must not repeat")
            if any(dep not in indices or dep >= step.order_index for dep in step.depends_on):
                raise ValueError("Dependencies must reference earlier steps")
        for milestone in self.milestones:
            if not milestone.title.strip() or milestone.after_step_index not in indices:
                raise ValueError("Milestones need a title and an existing step")
        return self

    def validate_window(self, days: int, today: date) -> None:
        deadline = today + timedelta(days=days - 1)
        if any(not today <= date.fromisoformat(step.intended_start) <= date.fromisoformat(step.intended_end) <= deadline for step in self.steps):
            raise ValueError("Plan dates fall outside the requested time window")


# ── /agent/chat ──────────────────────────────────────────────────

class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str

class StepContext(BaseModel):
    id: str | None = None
    title: str
    description: str
    status: str
    intended_start: str | None
    intended_end: str | None

class SubTaskContext(BaseModel):
    title: str
    detail: str
    status: str

class FocusedStepContext(StepContext):
    tasks: list[SubTaskContext]

class ProjectContext(BaseModel):
    idea: str            # "An app that helps people go from idea to launch"
    goal: str             # "MVP"
    steps: list[StepContext]   # full plan, for overall awareness regardless of scope
    # decisions were dropped once query_decisions existed as a tool — no more
    # paying for the same data as both an unconditional dump and an on-demand call

class PriorStepSummary(BaseModel):
    title: str
    summary: str


class NativeTurn(BaseModel):
    id: int
    format_version: Literal[1]
    messages_json: str

class ChatRequest(BaseModel):
    session_id: str
    project_id: str
    scope_type: Literal["step", "project"]
    focused_step: FocusedStepContext | None = None
    project_context: ProjectContext
    prior_steps: list[PriorStepSummary] = []
    history: list[ChatMessage]
    new_message: str
    summary: str | None = None
    native_turns: list[NativeTurn] = Field(default_factory=list)

# chat response is SSE stream — no response model needed
class SubTask(BaseModel):
    title: str
    detail: str

class GenerateTasksRequest(BaseModel):
    step_title: str
    step_description: str
    project_idea: str
    project_goal: str = ""
    intended_start: str | None = None
    intended_end: str | None = None
    decisions: list[str] = []

class GenerateTasksResponse(BaseModel):
    tasks: list[SubTask]


class SummaryRequest(BaseModel):
    messages: list[ChatMessage]
    existing_summary: str | None = None


class SummaryResponse(BaseModel):
    summary: str

# Web search tool
class WebSearchResultItem(BaseModel):
    title: str
    link: str
    snippet: str

class WebSearchResult(BaseModel):
    query: str
    results: list[WebSearchResultItem]


# ── /agent/embed ─────────────────────────────────────────────────

class EmbedRequest(BaseModel):
    text: str

class EmbedResponse(BaseModel):
    embedding: list[float]


# ── query_decisions tool ─────────────────────────────────────────

class DecisionSearchHit(BaseModel):
    id: str
    content: str
    created_at: str
    score: float

class DecisionSearchResult(BaseModel):
    query: str
    hits: list[DecisionSearchHit]

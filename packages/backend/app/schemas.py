# packages/backend/app/schemas.py

from pydantic import BaseModel, EmailStr, Field, field_validator
from typing import Literal
from datetime import date, timedelta
from pydantic import model_validator

# ── Tasks ────────────────────────────────────────────────────────

class Task(BaseModel):
    id: str
    title: str
    detail: str
    status: Literal["todo", "done"]
    order_index: int

# ── Steps ────────────────────────────────────────────────────────

class Step(BaseModel):
    id: str
    title: str
    description: str
    order_index: int
    status: Literal["todo", "in_progress", "blocked", "deferred", "done"]
    intended_start: str | None    # "YYYY-MM-DD"
    intended_end: str | None      # "YYYY-MM-DD"
    depends_on: list[str]         # list of step ids
    tasks: list[Task]             # empty until step is opened

# ── Milestones ───────────────────────────────────────────────────

class Milestone(BaseModel):
    id: str
    title: str
    step_id: str | None
    achieved_at: str | None       # ISO datetime string

# ── Projects ─────────────────────────────────────────────────────

class Project(BaseModel):
    id: str
    title: str
    category: str
    description: str
    idea: str
    goal: str
    plan_start: date | None = None
    complete_in: int | None = None
    status: Literal["active", "completed"]
    steps: list[Step]
    milestones: list[Milestone]

# ── Intake ───────────────────────────────────────────────────────

class IntakeRequest(BaseModel):
    category: str
    description: str
    idea: str

class ClarifyingQuestion(BaseModel):
    question: str

class ClarityResult(BaseModel):
    clarity_score: float
    needs_clarification: bool
    clarifying_questions: list[ClarifyingQuestion]
    enriched_idea: str | None = None   

class QAPair(BaseModel):
    question: str
    answer: str

class ClarityAnswersRequest(BaseModel):
    category: str
    idea: str
    previous_score: float
    answers: list[QAPair]  # ← matches agent's QAPair  

# ── Goals ────────────────────────────────────────────────────────

class GoalsRequest(BaseModel):
    category: str
    description: str
    idea: str

class Goal(BaseModel):
    title: str
    description: str
    complete_in: int

class GoalsResponse(BaseModel):
    goals: list[Goal]

# ── Create project ───────────────────────────────────────────────

class CreateProjectRequest(BaseModel):
    category: str
    description: str
    idea: str
    goal: str
    complete_in: int = Field(ge=1)
    clarifying_answers: list[QAPair] = []  # saved as Decisions once the project exists

# ── Projects (update) ────────────────────────────────────────────

class UpdateProjectRequest(BaseModel):
    status: Literal["active", "completed"] | None = None

# ── Steps (update) ───────────────────────────────────────────────

class UpdateStepRequest(BaseModel):
    status: Literal["todo", "in_progress", "blocked", "deferred", "done"] | None = None

# ── Milestones (update) ──────────────────────────────────────────

class UpdateMilestoneRequest(BaseModel):
    achieved: bool | None = None

# ── Tasks (update) ───────────────────────────────────────────────

class UpdateTaskRequest(BaseModel):
    status: Literal["todo", "done"] | None = None
    title: str | None = None

# ── Decisions ────────────────────────────────────────────────────

class Decision(BaseModel):
    id: str
    content: str
    created_at: str   # ISO datetime string

class DecisionSearchHit(BaseModel):
    id: str
    content: str
    created_at: str   # ISO datetime string
    score: float      # cosine similarity, 0..1 (higher = more relevant)

# ── Chat ─────────────────────────────────────────────────────────

class OpenSessionRequest(BaseModel):
    project_id: str
    scope_type: Literal["step", "project"]
    scope_step_id: str | None = None

class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str

class ChatSession(BaseModel):
    id: str
    project_id: str
    scope_type: Literal["step", "project"]
    scope_step_id: str | None
    summary: str | None = None
    messages: list[ChatMessage]

class SendMessageRequest(BaseModel):
    content: str
    request_id: str | None = None

# ── Agent response shapes (backend needs to parse these) ─────────

class StepPlan(BaseModel):
    title: str
    description: str
    order_index: int
    intended_start: str
    intended_end: str
    depends_on: list[int]

class MilestonePlan(BaseModel):
    title: str
    after_step_index: int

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


class PlanRequest(BaseModel):
    category: str | None = None
    description: str | None = None
    idea: str
    goal: str
    complete_in: int = Field(ge=1)
    plan_start: date = Field(default_factory=date.today)

class SubTask(BaseModel):
    title: str
    detail: str

class GenerateTasksResponse(BaseModel):
    tasks: list[SubTask]

# ── Auth ─────────────────────────────────────────────────────────

class RegisterRequest(BaseModel):
    email: EmailStr
    # 8 is a floor, not a policy — long enough to rule out "1234", short enough
    # not to push people towards writing it down
    password: str = Field(min_length=8, max_length=128)

    @field_validator("password")
    @classmethod
    def password_fits_bcrypt(cls, password: str) -> str:
        if len(password.encode("utf-8")) > 72:
            raise ValueError("Password must be at most 72 UTF-8 bytes; some characters use multiple bytes")
        return password


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class UserResponse(BaseModel):
    id: str
    email: str | None
    display_name: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserResponse

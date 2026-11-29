"""Interview preparation (spec 026 §8.4)."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from vacancy_aggregator.api.schemas.analyst import AnalystCommandRef


class InterviewStatus(BaseModel):
    available: bool
    reason: str | None  # what to set up when it is not
    commands: list[AnalystCommandRef]
    default_command: str | None
    questions: int
    mode: Literal["train", "exam"]
    profile_context: Literal["none", "years", "full"]
    due_topics: int  # topics whose review is due


class InterviewPlannedTopic(BaseModel):
    topic: str
    weight: float
    difficulty: int
    due: bool
    weak: bool
    in_vacancy: bool


class InterviewVacancyPlan(BaseModel):
    vacancy_id: int
    title: str
    seniority: str | None
    topics: list[InterviewPlannedTopic]


class InterviewCreate(BaseModel):
    vacancy_id: int | None = None  # None — a review session
    topics: list[str] | None = Field(None, max_length=100)  # None — the plan as proposed
    questions: int | None = Field(None, ge=1, le=100)
    mode: Literal["train", "exam"] | None = None
    profile_context: Literal["none", "years", "full"] | None = None
    command_id: str | None = None
    # The user's wishes from the chat (spec 045 §7.4): data for the questions' prompt.
    note: str | None = Field(None, max_length=4000)


class InterviewReply(BaseModel):
    answer: str | None = Field(None, max_length=20000)
    dont_know: bool = False


class InterviewAnswerOut(BaseModel):
    id: int
    n: int
    topic: str
    subtopic: str
    difficulty: int
    question: str
    answer: str | None
    score: int | None
    correct: str
    missing: list[str]
    reference: str
    asked_at: datetime
    answered_at: datetime | None
    wrong_grade: bool
    wrong_comment: str
    # {ask, grade | dont_know: {input, output, ms, tries}} (spec 026 §7.1); None — asked before it
    usage: dict[str, dict[str, int]] | None


class InterviewSessionSummary(BaseModel):
    id: int
    created_at: datetime
    finished_at: datetime | None
    kind: Literal["vacancy", "review"]
    vacancy_id: int | None
    vacancy_title: str
    mode: Literal["train", "exam"]
    questions: int
    answered: int
    avg_score: float | None
    status: str
    model: str
    topics: list[Any]  # the chosen topics' names in the plan's order; full items in the session
    tokens: dict[str, dict[str, int]]  # usage by step, as an answer's (§7.1); no `ms` before it


class InterviewSessionOut(InterviewSessionSummary):
    profile_context: str
    command_id: str | None
    preset_id: str | None = None
    topics: list[Any]
    context: dict[str, Any]
    prompts: dict[str, Any]
    summary: dict[str, Any] | None
    state: Literal["new", "waiting", "pending", "finished"]
    answers: list[InterviewAnswerOut]


class InterviewAnswerSession(BaseModel):
    id: int
    created_at: datetime
    kind: Literal["vacancy", "review"]
    vacancy_id: int | None
    vacancy_title: str
    mode: Literal["train", "exam"]
    status: str


class InterviewTopicAnswerOut(InterviewAnswerOut):
    """A question on a topic with its session (spec 026 §8.5)."""

    session: InterviewAnswerSession


class InterviewTopicOut(BaseModel):
    topic: str
    answers: int
    dont_know: int
    avg_score: float
    weakness: float
    weak: bool
    unlearned: bool
    last_difficulty: int
    box: int
    due_at: datetime
    due: bool


class InterviewAnswerPatch(BaseModel):
    wrong_grade: bool
    comment: str = ""

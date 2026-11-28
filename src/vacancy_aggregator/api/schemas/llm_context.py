"""The user's memory and extra profile facts (spec 053 §6)."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from vacancy_aggregator.domain.llm_context import DOCUMENT_MAX


class LlmContextUsage(BaseModel):
    """Where the extra profile is mixed in; unknown keys are an error."""

    model_config = ConfigDict(extra="forbid")

    chats: bool = True
    cover_letter: bool = True
    tailor: bool = True
    interview: bool = True


class LlmContextLimits(BaseModel):
    memory_chars: int
    profile_extra_chars: int


class LlmContextOut(BaseModel):
    memory: str
    memory_enabled: bool
    profile_extra: str
    usage: LlmContextUsage
    version: int
    updated_at: datetime | None
    limits: LlmContextLimits


class LlmContextWrite(BaseModel):
    memory: str = Field(default="", max_length=DOCUMENT_MAX)
    memory_enabled: bool = True
    profile_extra: str = Field(default="", max_length=DOCUMENT_MAX)
    usage: LlmContextUsage = Field(default_factory=LlmContextUsage)
    version: int

"""LLM settings and cover letter generations (specs 015 §7, 055 §8)."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from vacancy_aggregator.llm.config import (
    ChatLimits,
    CommandKind,
    ContextBlock,
    FeedReviewSettings,
    LetterLang,
)


class LlmKeyStatus(BaseModel):
    set: bool
    last4: str | None = None
    source: Literal["settings", "env"] | None = None


class LlmProviderModelIO(BaseModel):
    id: str
    name: str = ""
    pdf_input: bool | None = None
    context: int | None = None
    reasoning: bool | None = None


class LlmProviderIO(BaseModel):
    id: str
    name: str = ""
    protocol: Literal["anthropic", "openai"]
    base_url: str | None = None
    api_key_env: str | None = None
    pdf_input: bool = False
    params: dict[str, Any] = Field(default_factory=dict)
    models: list[LlmProviderModelIO] = Field(default_factory=list)


class LlmStepIO(BaseModel):
    prompt: str | None = None
    model: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)


class LlmCommandIO(BaseModel):
    id: str
    name: str = ""
    description: str = ""
    kind: CommandKind
    enabled: bool = True
    in_chat: bool | None = None
    provider: str | None = None
    model: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)
    prompt: str | None = None
    context: list[ContextBlock] = Field(default_factory=list)
    history: bool = True
    lang: LetterLang = "auto"
    steps: dict[str, LlmStepIO] = Field(default_factory=dict)
    review: FeedReviewSettings | None = None


class LlmChatTargetIO(BaseModel):
    provider: str
    model: str


class LlmDefaultsIO(BaseModel):
    chat: LlmChatTargetIO | None = None
    cover_letter: str | None = None
    tailor: str | None = None
    interview: str | None = None
    analyst: str | None = None
    metadata: str | None = None


class LlmConfigOut(BaseModel):
    providers: list[LlmProviderIO]
    commands: list[LlmCommandIO]
    defaults: LlmDefaultsIO = Field(default_factory=LlmDefaultsIO)
    limits: ChatLimits = Field(default_factory=ChatLimits)
    errors: list[str]
    warnings: list[str] = Field(default_factory=list)
    version: str
    keys: dict[str, LlmKeyStatus]
    known_params: dict[str, list[str]]


class LlmConfigWrite(BaseModel):
    providers: list[LlmProviderIO]
    commands: list[LlmCommandIO]
    defaults: LlmDefaultsIO = Field(default_factory=LlmDefaultsIO)
    limits: ChatLimits = Field(default_factory=ChatLimits)
    version: str | None = None


class LlmKeyWrite(BaseModel):
    value: str


class GenerationOut(BaseModel):
    id: int
    created_at: datetime
    vacancy_id: int | None
    vacancy_title: str | None
    cv_variant_id: int | None
    resume_mode: str
    resume_filename: str | None
    command_id: str | None
    preset_id: str | None = None
    prompt_id: str | None
    provider_id: str
    protocol: str
    model: str
    params: dict[str, Any]
    lang: str
    output: str
    status: str
    error: str | None
    input_tokens: int | None
    output_tokens: int | None
    duration_ms: int | None
    rating: int | None
    note: str
    applied: bool


class GenerationDetail(GenerationOut):
    system_prompt: str
    user_prompt: str
    resume_sha256: str | None


class GenerationsPage(BaseModel):
    items: list[GenerationOut]
    total: int


class GenerationPatch(BaseModel):
    rating: int | None = Field(None, ge=1, le=5)
    note: str | None = None


class GenerationIds(BaseModel):
    ids: list[int]


class GenerationSummaryRow(BaseModel):
    command_id: str | None
    provider_id: str
    model: str
    count: int
    rated: int
    avg_rating: float | None
    avg_input_tokens: float | None
    avg_output_tokens: float | None
    avg_duration_ms: float | None
    applied: int
    errors: int

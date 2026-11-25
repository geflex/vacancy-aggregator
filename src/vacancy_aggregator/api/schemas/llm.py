"""LLM settings and cover letter generations (spec 015)."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class LlmKeyStatus(BaseModel):
    set: bool
    last4: str | None = None
    source: Literal["settings", "env"] | None = None


class LlmProviderIO(BaseModel):
    id: str
    name: str = ""
    protocol: Literal["anthropic", "openai"]
    base_url: str | None = None
    api_key_env: str | None = None
    pdf_input: bool = False


class LlmPresetIO(BaseModel):
    id: str
    name: str = ""
    provider: str
    model: str
    params: dict[str, Any] = Field(default_factory=dict)
    system_prompt: str = ""
    pdf_input: bool | None = None


class AnalystPresetIO(BaseModel):
    """A preset of the analyst (spec 025 §6): a prompt per step, empty — the built-in one."""

    id: str
    name: str = ""
    provider: str
    model: str
    params: dict[str, Any] = Field(default_factory=dict)
    prompts: dict[str, str] = Field(default_factory=dict)


# Presets of the interview preparation (spec 026 §9) and of resume tailoring (spec 037 §4.1):
# the same shape, their own steps.
InterviewPresetIO = AnalystPresetIO
TailorPresetIO = AnalystPresetIO
# The hand fill of the vacancy's metadata (spec 047 §5.1).
MetadataPresetIO = AnalystPresetIO


class LlmConfigOut(BaseModel):
    providers: list[LlmProviderIO]
    presets: list[LlmPresetIO]
    default_preset: str | None
    errors: list[str]
    version: str
    keys: dict[str, LlmKeyStatus]
    known_params: dict[str, list[str]]
    default_system_prompt: str
    analyst_presets: list[AnalystPresetIO] = Field(default_factory=list)
    default_analyst_preset: str | None = None
    default_analyst_prompts: dict[str, str] = Field(default_factory=dict)  # step → built-in
    interview_presets: list[InterviewPresetIO] = Field(default_factory=list)
    default_interview_preset: str | None = None
    default_interview_prompts: dict[str, str] = Field(default_factory=dict)
    tailor_presets: list[TailorPresetIO] = Field(default_factory=list)
    default_tailor_preset: str | None = None
    default_tailor_prompts: dict[str, str] = Field(default_factory=dict)
    metadata_presets: list[MetadataPresetIO] = Field(default_factory=list)
    default_metadata_preset: str | None = None
    default_metadata_prompts: dict[str, str] = Field(default_factory=dict)


class LlmConfigWrite(BaseModel):
    providers: list[LlmProviderIO]
    presets: list[LlmPresetIO]
    default_preset: str | None = None
    version: str | None = None
    # Not sent — kept as they are (forms that edit only the cover-letter presets).
    analyst_presets: list[AnalystPresetIO] | None = None
    default_analyst_preset: str | None = None
    interview_presets: list[InterviewPresetIO] | None = None
    default_interview_preset: str | None = None
    tailor_presets: list[TailorPresetIO] | None = None
    default_tailor_preset: str | None = None
    metadata_presets: list[MetadataPresetIO] | None = None
    default_metadata_preset: str | None = None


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
    preset_id: str | None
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
    preset_id: str | None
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

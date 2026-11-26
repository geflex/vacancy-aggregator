"""`llm.yaml`: providers and presets (spec 015 §2).

A provider differs from another only by its protocol: `anthropic` (Messages API) or `openai`
(Chat Completions at `base_url`). A preset's `params` are request-body fields named the way the
provider's API names them; they are sent as is (§2.3).
"""

import re
from typing import Any, ClassVar, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from vacancy_aggregator.prompts import Library, Use

type Protocol = Literal["anthropic", "openai"]

PROTOCOLS: tuple[Protocol, ...] = ("anthropic", "openai")
# Set by the app itself (spec §2.3 p.2).
RESERVED_PARAMS = frozenset({"model", "messages", "system", "stream"})
# Hints for the UI (spec §2.3 p.5); any other key is allowed too.
KNOWN_PARAMS: dict[Protocol, list[str]] = {
    "anthropic": [
        "max_tokens",
        "temperature",
        "top_p",
        "top_k",
        "thinking",
        "output_config",
        "stop_sequences",
        "metadata",
    ],
    "openai": [
        "max_tokens",
        "max_completion_tokens",
        "temperature",
        "top_p",
        "reasoning_effort",
        "frequency_penalty",
        "presence_penalty",
        "seed",
        "stop",
        "stream_options",
        "verbosity",
        "response_format",
    ],
}

_ID = re.compile(r"^[a-z0-9][a-z0-9_.-]*$")


class LlmConfigError(Exception):
    def __init__(self, errors: list[str]) -> None:
        self.errors = errors
        super().__init__("; ".join(errors))


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _check_params(value: dict[str, Any]) -> dict[str, Any]:
    reserved = sorted(RESERVED_PARAMS & value.keys())
    if reserved:
        raise ValueError(f"задаются приложением, не в params: {', '.join(reserved)}")
    return value


def _check_id(value: str) -> str:
    if not _ID.match(value):
        raise ValueError("id: строчные латинские буквы, цифры, «-», «_», «.»")
    return value


def _check_prompt_ref(value: str) -> str:
    if not value or not _ID.match(value):
        raise ValueError(
            "промпт задаётся ссылкой на id из prompts.yaml; текст промпта здесь не хранится"
        )
    return value


class Provider(_Model):
    id: str
    name: str = ""
    protocol: Protocol
    base_url: str | None = None
    api_key_env: str | None = None
    pdf_input: bool = False

    _id = field_validator("id")(_check_id)

    @property
    def title(self) -> str:
        return self.name or self.id


class Preset(_Model):
    id: str
    name: str = ""
    provider: str
    model: str = Field(min_length=1)
    params: dict[str, Any] = Field(default_factory=dict)
    # The prompt library's id (spec 050 §4.1); empty — the built-in cover-letter prompt.
    prompt: str | None = None
    pdf_input: bool | None = None  # None — the provider's flag

    _id = field_validator("id")(_check_id)

    _params = field_validator("params")(_check_params)

    @field_validator("prompt")
    @classmethod
    def _prompt(cls, value: str | None) -> str | None:
        return _check_prompt_ref(value) if value is not None else None

    @model_validator(mode="before")
    @classmethod
    def _no_inline_prompt(cls, data: Any) -> Any:
        if isinstance(data, dict) and "system_prompt" in data:
            raise ValueError(
                "промпт задаётся ссылкой prompt; перенесите текст в prompts.yaml "
                "(va prompts migrate)"
            )
        return data

    @property
    def title(self) -> str:
        return self.name or self.id


# The analyst's LLM steps, each with its own system prompt (spec 025 §6).
ANALYST_STEPS = ("generate_sql", "answer")
# The interview preparation's LLM steps (spec 026 §4, §9).
INTERVIEW_STEPS = ("ask", "grade", "dont_know")
# The resume tailoring's step (spec 037 §4.1).
TAILOR_STEPS = ("suggest",)
# Filling the vacancy's metadata (spec 047 §5.1).
METADATA_STEPS = ("fill",)


class StepPreset(_Model):
    """A model for an agent: a prompt per step instead of one system prompt (spec 025 §6)."""

    STEPS: ClassVar[tuple[str, ...]] = ()

    id: str
    name: str = ""
    provider: str
    model: str = Field(min_length=1)
    params: dict[str, Any] = Field(default_factory=dict)
    # The prompt library's ids per step; empty or missing — the built-in prompt of the step.
    prompts: dict[str, str] = Field(default_factory=dict)

    _id = field_validator("id")(_check_id)

    _params = field_validator("params")(_check_params)

    @field_validator("prompts", mode="before")
    @classmethod
    def _drop_empty_steps(cls, value: Any) -> Any:
        if isinstance(value, dict):
            return {k: v for k, v in value.items() if v is not None}
        return value

    @field_validator("prompts")
    @classmethod
    def _prompts(cls, value: dict[str, str]) -> dict[str, str]:
        unknown = sorted(value.keys() - set(cls.STEPS))
        if unknown:
            raise ValueError(
                f"prompts: неизвестные шаги {', '.join(unknown)}; есть {', '.join(cls.STEPS)}"
            )
        for step, ref in value.items():
            try:
                _check_prompt_ref(ref)
            except ValueError as exc:
                raise ValueError(f"prompts.{step}: {exc}") from exc
        return value

    @property
    def title(self) -> str:
        return self.name or self.id


class AnalystPreset(StepPreset):
    """A model for the analyst (spec 025 §6)."""

    STEPS = ANALYST_STEPS


class InterviewPreset(StepPreset):
    """A model for the interview preparation (spec 026 §9): one model for every step."""

    STEPS = INTERVIEW_STEPS


class TailorPreset(StepPreset):
    """A model for tailoring a resume to a vacancy (spec 037 §4.1): one step, `suggest`."""

    STEPS = TAILOR_STEPS


class MetadataPreset(StepPreset):
    """A model for filling the vacancy's metadata (spec 047 §5.1): one step, `fill`."""

    STEPS = METADATA_STEPS


class LlmConfig(_Model):
    providers: list[Provider] = Field(default_factory=list)
    presets: list[Preset] = Field(default_factory=list)
    default_preset: str | None = None
    analyst_presets: list[AnalystPreset] = Field(default_factory=list)
    default_analyst_preset: str | None = None
    interview_presets: list[InterviewPreset] = Field(default_factory=list)
    default_interview_preset: str | None = None
    tailor_presets: list[TailorPreset] = Field(default_factory=list)
    default_tailor_preset: str | None = None
    metadata_presets: list[MetadataPreset] = Field(default_factory=list)
    default_metadata_preset: str | None = None

    def provider(self, provider_id: str) -> Provider | None:
        return next((p for p in self.providers if p.id == provider_id), None)

    def preset(self, preset_id: str) -> Preset | None:
        return next((p for p in self.presets if p.id == preset_id), None)

    def analyst_preset(self, preset_id: str) -> AnalystPreset | None:
        return next((p for p in self.analyst_presets if p.id == preset_id), None)

    def interview_preset(self, preset_id: str) -> InterviewPreset | None:
        return next((p for p in self.interview_presets if p.id == preset_id), None)

    def tailor_preset(self, preset_id: str) -> TailorPreset | None:
        return next((p for p in self.tailor_presets if p.id == preset_id), None)

    def metadata_preset(self, preset_id: str) -> MetadataPreset | None:
        return next((p for p in self.metadata_presets if p.id == preset_id), None)

    def pdf_input(self, preset: Preset) -> bool:
        if preset.pdf_input is not None:
            return preset.pdf_input
        provider = self.provider(preset.provider)
        return bool(provider and provider.pdf_input)


def _format(exc: ValidationError) -> list[str]:
    out = []
    for err in exc.errors():
        loc = ".".join(str(p) for p in err["loc"])
        msg = err["msg"].removeprefix("Value error, ")
        out.append(f"{loc}: {msg}" if loc else msg)
    return out


def prompt_uses(config: LlmConfig) -> list[Use]:
    """Every place in llm.yaml where a prompt is chosen (spec 050 §4.4)."""
    uses: list[Use] = []
    for item in config.presets:
        if item.prompt:
            uses.append(Use(item.prompt, label=f"presets.{item.id}"))
    groups: tuple[tuple[str, str, list[Any]], ...] = (
        ("analyst_presets", "analyst", config.analyst_presets),
        ("interview_presets", "interview", config.interview_presets),
        ("tailor_presets", "tailor", config.tailor_presets),
        ("metadata_presets", "metadata", config.metadata_presets),
    )
    for field, feature, presets in groups:
        for item in presets:
            for step, ref in item.prompts.items():
                if ref:
                    uses.append(Use(ref, f"{feature}.{step}", f"{field}.{item.id}.{step}"))
    return uses


def validate_prompts(config: LlmConfig, library: Library) -> list[str]:
    """The prompt references of llm.yaml against the library; empty — everything resolves."""
    return library.check_uses(prompt_uses(config))


def parse_config(data: Any) -> LlmConfig:
    """The plain document as a config; raises LlmConfigError with every problem found."""
    if data is None:
        return LlmConfig()
    if not isinstance(data, dict):
        raise LlmConfigError(["ожидается словарь с providers и presets"])
    try:
        config = LlmConfig.model_validate(data)
    except ValidationError as exc:
        raise LlmConfigError(_format(exc)) from exc
    errors: list[str] = []
    groups: tuple[tuple[str, list[Any]], ...] = (
        ("providers", config.providers),
        ("presets", config.presets),
        ("analyst_presets", config.analyst_presets),
        ("interview_presets", config.interview_presets),
        ("tailor_presets", config.tailor_presets),
        ("metadata_presets", config.metadata_presets),
    )
    for kind, items in groups:
        seen: set[str] = set()
        for item in items:
            if item.id in seen:
                errors.append(f"{kind}: повторяется id {item.id!r}")
            seen.add(item.id)
    for p in config.providers:
        if p.protocol == "openai" and not p.base_url:
            errors.append(f"providers.{p.id}: для протокола openai нужен base_url")
    for preset in config.presets:
        if config.provider(preset.provider) is None:
            errors.append(f"presets.{preset.id}: нет провайдера {preset.provider!r}")
    if config.default_preset and config.preset(config.default_preset) is None:
        errors.append(f"default_preset: нет пресета {config.default_preset!r}")
    for analyst in config.analyst_presets:
        if config.provider(analyst.provider) is None:
            errors.append(f"analyst_presets.{analyst.id}: нет провайдера {analyst.provider!r}")
    default = config.default_analyst_preset
    if default and config.analyst_preset(default) is None:
        errors.append(f"default_analyst_preset: нет пресета аналитика {default!r}")
    for interview in config.interview_presets:
        if config.provider(interview.provider) is None:
            errors.append(
                f"interview_presets.{interview.id}: нет провайдера {interview.provider!r}"
            )
    default = config.default_interview_preset
    if default and config.interview_preset(default) is None:
        errors.append(f"default_interview_preset: нет пресета подготовки {default!r}")
    for tailor in config.tailor_presets:
        if config.provider(tailor.provider) is None:
            errors.append(f"tailor_presets.{tailor.id}: нет провайдера {tailor.provider!r}")
    default = config.default_tailor_preset
    if default and config.tailor_preset(default) is None:
        errors.append(f"default_tailor_preset: нет пресета адаптации {default!r}")
    for metadata in config.metadata_presets:
        if config.provider(metadata.provider) is None:
            errors.append(f"metadata_presets.{metadata.id}: нет провайдера {metadata.provider!r}")
    default = config.default_metadata_preset
    if default and config.metadata_preset(default) is None:
        errors.append(f"default_metadata_preset: нет пресета дозаполнения {default!r}")
    if errors:
        raise LlmConfigError(errors)
    return config

"""`llm.yaml`: providers, commands, defaults and chat limits (spec 055).

A provider differs from another by its protocol (`anthropic` Messages API or `openai` Chat
Completions at `base_url`). It also carries the request-body defaults (`params`) and the manual
list of models. A command is a self-contained preset: provider, model, params and — for feature
commands — a prompt, model and params per step. Effective params are merged provider → command →
step; the provider's API names the request-body fields, they are sent as is (015 §2.3).
"""

import re
from dataclasses import dataclass
from typing import Any, ClassVar, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from vacancy_aggregator.config.models import PLATFORMS
from vacancy_aggregator.prompts import Library, Use

type Protocol = Literal["anthropic", "openai"]
type CommandKind = Literal[
    "prompt", "cover_letter", "tailor", "interview", "analyst", "metadata", "feed_review"
]
type ContextBlock = Literal["vacancy", "resume", "draft", "profile-extra"]
type LetterLang = Literal["auto", "ru", "en"]

PROTOCOLS: tuple[Protocol, ...] = ("anthropic", "openai")
KINDS: tuple[CommandKind, ...] = (
    "prompt",
    "cover_letter",
    "tailor",
    "interview",
    "analyst",
    "metadata",
    "feed_review",
)
# Kinds that can be started from the chat's `/` prompt (spec 055 §3.2).
CHAT_KINDS: tuple[CommandKind, ...] = (
    "prompt",
    "cover_letter",
    "tailor",
    "interview",
)
CONTEXT_BLOCKS: tuple[ContextBlock, ...] = ("vacancy", "resume", "draft", "profile-extra")
# Built-in chat commands are always available and cannot be redefined (spec 045 §4.4).
RESERVED_IDS = frozenset({"clear", "help", "memory", "profile-extra"})

# The LLM steps of a feature command (spec 055 §3.3).
STEPS_BY_KIND: dict[str, tuple[str, ...]] = {
    "tailor": ("suggest",),
    "interview": ("ask", "grade", "dont_know"),
    "analyst": ("generate_sql", "answer"),
    "metadata": ("fill",),
    "feed_review": ("triage", "decide"),
}
ANALYST_STEPS = STEPS_BY_KIND["analyst"]
INTERVIEW_STEPS = STEPS_BY_KIND["interview"]
TAILOR_STEPS = STEPS_BY_KIND["tailor"]
METADATA_STEPS = STEPS_BY_KIND["metadata"]
FEED_REVIEW_STEPS = STEPS_BY_KIND["feed_review"]

# Set by the app itself (spec 015 §2.3 p.2).
RESERVED_PARAMS = frozenset({"model", "messages", "system", "stream"})
# Hints for the UI (spec 015 §2.3 p.5); any other key is allowed too.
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
        "enable_thinking",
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


def merge_params(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """The request body: `override` wins, `None` removes the inherited key (spec 055 §4.2)."""
    out = {k: v for k, v in base.items() if v is not None}
    for key, value in override.items():
        if value is None:
            out.pop(key, None)
        else:
            out[key] = value
    return out


@dataclass(frozen=True)
class LLMRequest:
    """What a command/step sends: the model, the request body and the prompt reference."""

    model: str
    params: dict[str, Any]
    prompt: str | None


class ProviderModel(_Model):
    id: str = Field(min_length=1)
    name: str = ""
    pdf_input: bool | None = None
    context: int | None = None
    reasoning: bool | None = None

    @property
    def title(self) -> str:
        return self.name or self.id


class Provider(_Model):
    id: str
    name: str = ""
    protocol: Protocol
    base_url: str | None = None
    api_key_env: str | None = None
    pdf_input: bool = False
    params: dict[str, Any] = Field(default_factory=dict)
    models: list[ProviderModel] = Field(default_factory=list)

    _id = field_validator("id")(_check_id)

    _params = field_validator("params")(_check_params)

    @field_validator("models", mode="before")
    @classmethod
    def _models(cls, value: Any) -> Any:
        # `models: [claude-sonnet-5-5]` is a short form of a model entry.
        if isinstance(value, list):
            return [{"id": item} if isinstance(item, str) else item for item in value]
        return value

    @property
    def title(self) -> str:
        return self.name or self.id

    def model(self, model_id: str) -> ProviderModel | None:
        return next((m for m in self.models if m.id == model_id), None)


class FeedReviewConfirm(_Model):
    """Which proposed action kinds wait for the user (spec 052 §6.2)."""

    hide: bool = True
    priority: bool = True
    notes: bool = True
    delete: bool = True
    metadata: bool = True


class FeedReviewSettings(_Model):
    """The feed review run: one limit, reviewed marks, the tailoring policy, confirmation."""

    max_items: int = Field(50, ge=1, le=500)
    skip_reviewed: bool = True
    no_tailor_platforms: list[str] = Field(default_factory=lambda: ["hh"])
    confirm: FeedReviewConfirm = FeedReviewConfirm()

    @field_validator("no_tailor_platforms")
    @classmethod
    def _platforms(cls, value: list[str]) -> list[str]:
        cleaned = list(dict.fromkeys(v.strip() for v in value))
        if any(not v for v in cleaned):
            raise ValueError("no_tailor_platforms: пустая платформа")
        unknown = [v for v in cleaned if v not in PLATFORMS]
        if unknown:
            raise ValueError(f"no_tailor_platforms: неизвестные платформы {', '.join(unknown)}")
        return cleaned


class Step(_Model):
    """One LLM call of a feature command (spec 055 §3.3)."""

    prompt: str | None = None
    model: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)

    _params = field_validator("params")(_check_params)

    @field_validator("prompt")
    @classmethod
    def _prompt(cls, value: str | None) -> str | None:
        return _check_prompt_ref(value) if value else None

    @field_validator("model")
    @classmethod
    def _model(cls, value: str | None) -> str | None:
        return value.strip() or None if value is not None else None


class ChatCommand(_Model):
    """A chat command and a feature's model configuration in one record (spec 055 §3.2)."""

    STEPS: ClassVar[tuple[str, ...]] = ()

    id: str
    name: str = ""
    description: str = ""
    kind: CommandKind
    enabled: bool = True
    # None — the default for the kind: shown for `prompt`, hidden for feature commands.
    in_chat: bool | None = None
    provider: str | None = None
    model: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)
    # `prompt`/`cover_letter` only: one prompt instead of steps.
    prompt: str | None = None
    context: list[ContextBlock] = Field(default_factory=list)
    history: bool = False
    lang: LetterLang = "auto"
    steps: dict[str, Step] = Field(default_factory=dict)
    review: FeedReviewSettings | None = None

    _id = field_validator("id")(_check_id)

    _params = field_validator("params")(_check_params)

    @field_validator("prompt")
    @classmethod
    def _prompt(cls, value: str | None) -> str | None:
        return _check_prompt_ref(value) if value else None

    @field_validator("provider")
    @classmethod
    def _provider(cls, value: str | None) -> str | None:
        return value.strip() or None if value is not None else None

    @field_validator("model")
    @classmethod
    def _model(cls, value: str | None) -> str | None:
        return value.strip() or None if value is not None else None

    @model_validator(mode="before")
    @classmethod
    def _no_preset(cls, data: Any) -> Any:
        if isinstance(data, dict):
            if "preset" in data:
                raise ValueError(
                    "поле preset убрано: команда сама задаёт provider, model, params и steps "
                    "(va llm migrate)"
                )
            if "history" not in data and data.get("kind") == "prompt":
                data["history"] = True
        return data

    @property
    def title(self) -> str:
        return self.name or self.id

    @property
    def chat_visible(self) -> bool:
        """Whether `/` shows it (spec 055 §3.2); feature commands are hidden by default."""
        if self.in_chat is not None:
            return self.in_chat
        return self.kind == "prompt"

    @property
    def steps_required(self) -> tuple[str, ...]:
        return STEPS_BY_KIND.get(self.kind, ())


def review_settings(command: ChatCommand) -> FeedReviewSettings:
    """The run rules of a feed review command; defaults when the command omits them."""
    return command.review or FeedReviewSettings()


class ChatLimits(_Model):
    history_chars: int = Field(60000, gt=0)
    vacancy_chars: int = Field(12000, gt=0)
    resume_chars: int = Field(30000, gt=0)
    draft_chars: int = Field(20000, gt=0)


class ChatTarget(_Model):
    """The free chat's default model (spec 055 §3.4)."""

    provider: str
    model: str = Field(min_length=1)


class Defaults(_Model):
    chat: ChatTarget | None = None
    cover_letter: str | None = None
    tailor: str | None = None
    interview: str | None = None
    analyst: str | None = None
    metadata: str | None = None


class LlmConfig(_Model):
    providers: list[Provider] = Field(default_factory=list)
    commands: list[ChatCommand] = Field(default_factory=list)
    defaults: Defaults = Defaults()
    limits: ChatLimits = ChatLimits()

    def provider(self, provider_id: str | None) -> Provider | None:
        if provider_id is None:
            return None
        return next((p for p in self.providers if p.id == provider_id), None)

    def command(self, command_id: str | None) -> ChatCommand | None:
        if command_id is None:
            return None
        return next((c for c in self.commands if c.id == command_id), None)

    def commands_of_kind(self, kind: CommandKind) -> list[ChatCommand]:
        return [c for c in self.commands if c.kind == kind]

    def enabled_commands(self) -> list[ChatCommand]:
        return [c for c in self.commands if c.enabled]

    def default_command(self, kind: CommandKind) -> ChatCommand | None:
        """The feature's default: `defaults.<kind>`, else the first enabled one (spec 055 §3.4)."""
        chosen = None
        if kind in ("cover_letter", "tailor", "interview", "analyst", "metadata"):
            chosen = getattr(self.defaults, kind)
        command = self.command(chosen)
        if command is not None and command.enabled and command.kind == kind:
            return command
        return next((c for c in self.commands if c.kind == kind and c.enabled), None)

    def model_entry(self, provider_id: str | None, model_id: str | None) -> ProviderModel | None:
        provider = self.provider(provider_id)
        if provider is None or not model_id:
            return None
        return provider.model(model_id)

    def pdf_input(self, provider_id: str | None, model_id: str | None) -> bool:
        provider = self.provider(provider_id)
        if provider is None:
            return False
        entry = provider.model(model_id or "")
        if entry is not None and entry.pdf_input is not None:
            return entry.pdf_input
        return provider.pdf_input

    def step(self, command: ChatCommand, step: str) -> Step:
        return command.steps.get(step) or Step()

    def request_params(
        self,
        provider_id: str | None,
        command: ChatCommand | None = None,
        step: str | None = None,
    ) -> dict[str, Any]:
        """The request body: provider → command → step; `None` removes a key (spec 055 §4.2)."""
        provider = self.provider(provider_id)
        params: dict[str, Any] = {}
        if provider is not None:
            params = merge_params(params, provider.params)
        if command is not None:
            params = merge_params(params, command.params)
            if step is not None:
                params = merge_params(params, self.step(command, step).params)
        if provider is not None and provider.protocol == "anthropic" and "max_tokens" not in params:
            params["max_tokens"] = 1024
        return params

    def effective(
        self,
        command: ChatCommand,
        *,
        provider_id: str | None = None,
        model: str | None = None,
        step: str | None = None,
    ) -> LLMRequest:
        """The model, request body and prompt of one call (spec 055 §4.2).

        `provider_id`/`model` are the chat's choice, used by a `prompt` command that has none.
        """
        resolved_provider = command.provider or provider_id
        step_def = self.step(command, step) if step is not None else Step()
        resolved_model = step_def.model or command.model or model or ""
        params = self.request_params(resolved_provider, command, step)
        return LLMRequest(
            resolved_model, params, step_def.prompt or (command.prompt if step is None else None)
        )


def _format(exc: ValidationError) -> list[str]:
    out = []
    for err in exc.errors():
        loc = ".".join(str(p) for p in err["loc"])
        msg = err["msg"].removeprefix("Value error, ")
        out.append(f"{loc}: {msg}" if loc else msg)
    return out


def _command_errors(command: ChatCommand) -> list[str]:
    where = f"commands.{command.id}"
    errors: list[str] = []
    if command.id in RESERVED_IDS:
        errors.append(f"{where}: id зарезервирован")
    if command.provider is None != command.model is None:
        errors.append(f"{where}: provider и model задаются вместе")
    if command.kind != "prompt":
        if command.provider is None:
            errors.append(f"{where}: для kind={command.kind} нужен provider")
        if command.model is None:
            errors.append(f"{where}: для kind={command.kind} нужна model")
    if command.kind == "prompt" and not command.prompt:
        errors.append(f"{where}: для kind=prompt нужен prompt")
    if command.kind not in ("prompt", "cover_letter") and command.prompt is not None:
        errors.append(f"{where}: у фича-команды не задаётся prompt")
    if command.kind != "prompt" and command.context:
        errors.append(f"{where}: context — только у kind=prompt")
    if command.kind != "prompt" and command.history:
        errors.append(f"{where}: history — только у kind=prompt")
    if command.kind != "cover_letter" and command.lang != "auto":
        errors.append(f"{where}: lang — только у kind=cover_letter")
    if command.kind != "feed_review" and command.review is not None:
        errors.append(f"{where}: review — только у kind=feed_review")
    if command.kind == "feed_review":
        if command.in_chat:
            errors.append(f"{where}: у kind=feed_review не задаётся in_chat")
        for step in ("triage", "decide"):
            if not command.steps.get(step) or not command.steps[step].prompt:
                errors.append(f"{where}: для kind=feed_review нужен steps.{step}.prompt")
    if command.kind in ("analyst", "metadata") and command.in_chat:
        errors.append(f"{where}: kind={command.kind} не запускается из чата")
    allowed = set(STEPS_BY_KIND.get(command.kind, ()))
    unknown_steps = sorted(command.steps.keys() - allowed)
    if unknown_steps:
        errors.append(
            f"{where}: steps — неизвестные шаги {', '.join(unknown_steps)}; "
            f"есть {', '.join(allowed) or '—'}"
        )
    for name, item in command.steps.items():
        if item.model is None:
            continue
        if command.provider is None:
            errors.append(f"{where}.steps.{name}: model без provider команды")
    if len(command.context) > len(CONTEXT_BLOCKS):
        errors.append(f"{where}: context — не больше четырёх блоков")
    if len(set(command.context)) != len(command.context):
        errors.append(f"{where}: context — блоки не повторяются")
    return errors


def parse_config(data: Any) -> LlmConfig:
    """The plain document as a config; raises LlmConfigError with every problem found."""
    if data is None:
        return LlmConfig()
    if not isinstance(data, dict):
        raise LlmConfigError(["ожидается словарь с providers, commands, defaults и limits"])
    legacy = sorted(
        key
        for key in (
            "presets",
            "default_preset",
            "analyst_presets",
            "default_analyst_preset",
            "interview_presets",
            "default_interview_preset",
            "tailor_presets",
            "default_tailor_preset",
            "metadata_presets",
            "default_metadata_preset",
        )
        if key in data
    )
    if legacy:
        raise LlmConfigError(
            [
                f"конфиг устарел: разделы {', '.join(legacy)} перенесены в commands; "
                "выполните `va llm migrate`"
            ]
        )
    try:
        config = LlmConfig.model_validate(data)
    except ValidationError as exc:
        raise LlmConfigError(_format(exc)) from exc
    errors: list[str] = []
    groups: tuple[tuple[str, list[Any]], ...] = (
        ("providers", config.providers),
        ("commands", config.commands),
    )
    for kind, items in groups:
        ids: set[str] = set()
        for item in items:
            if item.id in ids:
                errors.append(f"{kind}: повторяется id {item.id!r}")
            ids.add(item.id)
    for provider in config.providers:
        if provider.protocol == "openai" and not provider.base_url:
            errors.append(f"providers.{provider.id}: для протокола openai нужен base_url")
        model_ids: set[str] = set()
        for model in provider.models:
            if model.id in model_ids:
                errors.append(f"providers.{provider.id}.models: повторяется id {model.id!r}")
            model_ids.add(model.id)
    for command in config.commands:
        errors.extend(_command_errors(command))
        if command.provider is not None and config.provider(command.provider) is None:
            errors.append(f"commands.{command.id}: нет провайдера {command.provider!r}")
    for target in (config.defaults.chat,):
        if target is not None and config.provider(target.provider) is None:
            errors.append(f"defaults.chat: нет провайдера {target.provider!r}")
    for kind in ("cover_letter", "tailor", "interview", "analyst", "metadata"):
        chosen = getattr(config.defaults, kind)
        if chosen is None:
            continue
        default_command = config.command(chosen)
        if default_command is None:
            errors.append(f"defaults.{kind}: нет команды {chosen!r}")
        elif default_command.kind != kind:
            errors.append(f"defaults.{kind}: команда {chosen!r} — вида {default_command.kind}")
        elif not default_command.enabled:
            errors.append(f"defaults.{kind}: команда {chosen!r} выключена")
    enabled_reviews = [c for c in config.commands if c.kind == "feed_review" and c.enabled]
    if len(enabled_reviews) > 1:
        errors.append("commands: допускается только одна включённая команда kind=feed_review")
    if errors:
        raise LlmConfigError(errors)
    return config


def warnings(config: LlmConfig) -> list[str]:
    """Non-fatal problems of the config: a model outside the provider's manual list."""
    out: list[str] = []
    if config.defaults.chat is not None:
        provider = config.provider(config.defaults.chat.provider)
        if (
            provider is not None
            and provider.models
            and provider.model(config.defaults.chat.model) is None
        ):
            out.append(
                f"defaults.chat: модели {config.defaults.chat.model!r} нет в списке "
                f"провайдера {provider.id!r}"
            )
    for command in config.commands:
        provider = config.provider(command.provider)
        if provider is None or not provider.models:
            continue
        checks: list[tuple[str, str]] = []
        if command.model is not None:
            checks.append((f"commands.{command.id}", command.model))
        for name, step in command.steps.items():
            if step.model is not None:
                checks.append((f"commands.{command.id}.steps.{name}", step.model))
        for where, model_id in checks:
            if provider.model(model_id) is None:
                out.append(
                    f"{where}: модели {model_id!r} нет в списке провайдера "
                    f"{provider.id!r}; проверьте имя или добавьте модель в настройках"
                )
    return out


def prompt_uses(config: LlmConfig) -> list[Use]:
    """Every place in llm.yaml where a prompt is chosen (spec 050 §4.4, 055 §6.2)."""
    uses: list[Use] = []
    for command in config.commands:
        if command.prompt:
            uses.append(Use(command.prompt, label=f"commands.{command.id}"))
        for step, item in command.steps.items():
            if item.prompt:
                uses.append(
                    Use(
                        item.prompt,
                        f"{command.kind}.{step}",
                        f"commands.{command.id}.{step}",
                    )
                )
    return uses


def validate_prompts(config: LlmConfig, library: Library) -> list[str]:
    """The prompt references of llm.yaml against the library; empty — everything resolves."""
    return library.check_uses(prompt_uses(config))


def prompt_matches(feature: str, step: str | None, for_values: list[str] | None) -> bool:
    """Whether a prompt's `for` accepts this command kind/step (spec 055 §6.1)."""
    values = [v for v in (for_values or []) if v]
    if not values:
        return True
    if step is None:
        return feature in values
    return feature in values or f"{feature}.{step}" in values


def prompt_binding_errors(config: LlmConfig, library: Library) -> list[str]:
    """Selected prompts whose `for` does not accept the command kind/step (spec 055 §6.1)."""
    errors: list[str] = []
    checks: list[tuple[str, str, str, str | None]] = []
    for command in config.commands:
        if command.prompt:
            checks.append((command.prompt, f"commands.{command.id}", command.kind, None))
        for step_name, item in command.steps.items():
            if item.prompt:
                checks.append(
                    (item.prompt, f"commands.{command.id}.{step_name}", command.kind, step_name)
                )
    for prompt_id, where, feature, step in checks:
        found = library.get(prompt_id)
        if found is None:
            continue
        if not prompt_matches(feature, step, getattr(found, "for_", None)):
            places = ", ".join(getattr(found, "for_", []) or [])
            errors.append(
                f"{where}: промпт {prompt_id!r} предназначен для {places or 'другой фичи'}"
            )
    return errors

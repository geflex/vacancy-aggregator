"""The prompt library's own prompts (spec 050 §3.1–§3.2).

A prompt is a named system instruction; presets and chat commands keep only its id. Built-in
prompts live in `builtin.py` and are read-only, so their ids are reserved here.
"""

import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

BUILTIN_PREFIX = "builtin."
_ID = re.compile(r"^[a-z0-9][a-z0-9_.-]*$")

# Where a prompt may be used (spec 055 §6.1): a command kind or a kind.step.
PURPOSES: tuple[str, ...] = (
    "prompt",
    "cover_letter",
    "tailor",
    "interview",
    "interview.ask",
    "interview.grade",
    "interview.dont_know",
    "analyst",
    "analyst.generate_sql",
    "analyst.answer",
    "metadata",
    "feed_review",
    "feed_review.triage",
    "feed_review.decide",
)


class PromptConfigError(Exception):
    def __init__(self, errors: list[str]) -> None:
        self.errors = errors
        super().__init__("; ".join(errors))


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


def _check_id(value: str) -> str:
    if not _ID.match(value):
        raise ValueError("id: строчные латинские буквы, цифры, «-», «_», «.»")
    if value.startswith(BUILTIN_PREFIX):
        raise ValueError(f"id с префиксом {BUILTIN_PREFIX!r} зарезервирован за встроенными")
    return value


def normalized(text: str) -> str:
    """Text with any runs of whitespace folded: the `requires` check ignores their layout."""
    return " ".join(text.split())


def missing_mentions(text: str, requires: list[str] | tuple[str, ...]) -> list[str]:
    """The required mentions that do not occur in the text (case-insensitive, literal)."""
    haystack = normalized(text).casefold()
    return [r for r in requires if normalized(r).casefold() not in haystack]


class Prompt(_Model):
    id: str
    name: str = ""
    text: str
    requires: list[str] = Field(default_factory=list)
    # The places this prompt is meant for; empty — universal (spec 055 §6.1).
    for_: list[str] = Field(default_factory=list, alias="for")

    _id = field_validator("id")(_check_id)

    @field_validator("text")
    @classmethod
    def _text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("текст промпта пустой")
        return value

    @field_validator("requires")
    @classmethod
    def _requires(cls, value: list[str]) -> list[str]:
        out: list[str] = []
        for item in value:
            mention = item.strip()
            if not mention:
                raise ValueError("обязательное упоминание не может быть пустым")
            if mention in out:
                raise ValueError(f"обязательное упоминание {mention!r} повторяется")
            out.append(mention)
        return out

    @field_validator("for_")
    @classmethod
    def _for(cls, value: list[str]) -> list[str]:
        out: list[str] = []
        for item in value:
            purpose = item.strip()
            if purpose not in PURPOSES:
                raise ValueError(
                    f"for: неизвестное назначение {purpose!r}; есть {', '.join(PURPOSES)}"
                )
            if purpose in out:
                raise ValueError(f"for: назначение {purpose!r} повторяется")
            out.append(purpose)
        return out

    @property
    def title(self) -> str:
        return self.name or self.id


class PromptConfig(_Model):
    prompts: list[Prompt] = Field(default_factory=list)

    def prompt(self, prompt_id: str) -> Prompt | None:
        return next((p for p in self.prompts if p.id == prompt_id), None)


def _format(exc: ValidationError) -> list[str]:
    out = []
    for err in exc.errors():
        loc = ".".join(str(p) for p in err["loc"])
        msg = err["msg"].removeprefix("Value error, ")
        out.append(f"{loc}: {msg}" if loc else msg)
    return out


def parse_prompts(data: Any) -> PromptConfig:
    """The plain document as a config; raises PromptConfigError with every problem found."""
    if data is None:
        return PromptConfig()
    if not isinstance(data, dict):
        raise PromptConfigError(["ожидается словарь с prompts"])
    try:
        config = PromptConfig.model_validate(data)
    except ValidationError as exc:
        raise PromptConfigError(_format(exc)) from exc
    errors: list[str] = []
    seen: set[str] = set()
    for prompt in config.prompts:
        where = f"prompts.{prompt.id}"
        if prompt.id in seen:
            errors.append(f"prompts: повторяется id {prompt.id!r}")
        seen.add(prompt.id)
        missing = missing_mentions(prompt.text, prompt.requires)
        if missing:
            errors.append(
                f"{where}: нет обязательных упоминаний: {', '.join(repr(m) for m in missing)}"
            )
    if errors:
        raise PromptConfigError(errors)
    return config


def prompt_data(prompt: Prompt) -> dict[str, Any]:
    data: dict[str, Any] = {"id": prompt.id}
    if prompt.name:
        data["name"] = prompt.name
    data["text"] = prompt.text
    if prompt.requires:
        data["requires"] = list(prompt.requires)
    if prompt.for_:
        data["for"] = list(prompt.for_)
    return data


def config_data(config: PromptConfig) -> dict[str, Any]:
    return {"prompts": [prompt_data(p) for p in config.prompts]}

"""`config/chat.yaml`: the command library of the vacancy chat (spec 045 §4.1).

A command is either a free prompt from the library plus context blocks, or an existing feature
(`tailor`, `cover_letter`, `interview`). The file is edited by hand and from the UI; like
`llm.yaml`, a file with errors does not replace the config in use.
"""

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from vacancy_aggregator.prompts import Library, Use

type CommandKind = Literal["prompt", "tailor", "cover_letter", "interview"]
type ContextBlock = Literal["vacancy", "resume", "draft"]
type LetterLang = Literal["auto", "ru", "en"]

KINDS: tuple[CommandKind, ...] = ("prompt", "tailor", "cover_letter", "interview")
CONTEXT_BLOCKS: tuple[ContextBlock, ...] = ("vacancy", "resume", "draft")
# Built-in commands are always available and cannot be redefined (spec §4.4).
RESERVED_IDS = frozenset({"clear", "help"})

_ID = re.compile(r"^[a-z0-9][a-z0-9_.-]*$")


class ChatConfigError(Exception):
    def __init__(self, errors: list[str]) -> None:
        self.errors = errors
        super().__init__("; ".join(errors))


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _check_id(value: str) -> str:
    if not _ID.match(value):
        raise ValueError("id: строчные латинские буквы, цифры, «-», «_», «.»")
    return value


class ChatCommand(_Model):
    id: str
    name: str = ""
    description: str = ""
    kind: CommandKind
    # `prompt` commands only: the library prompt, the context blocks and whether the history goes.
    prompt: str | None = None
    context: list[ContextBlock] = Field(default_factory=list)
    history: bool = True
    # An override of the chat's preset: a general one for `prompt`/`cover_letter`, the feature's own
    # for `tailor`/`interview`; None — the default of the feature / the chat.
    preset: str | None = None
    lang: LetterLang = "auto"  # `cover_letter` only
    enabled: bool = True

    _id = field_validator("id")(_check_id)

    @property
    def title(self) -> str:
        return self.name or self.id


class ChatLimits(_Model):
    history_chars: int = Field(60000, gt=0)
    vacancy_chars: int = Field(12000, gt=0)
    resume_chars: int = Field(30000, gt=0)
    draft_chars: int = Field(20000, gt=0)


class ChatConfig(_Model):
    default_preset: str | None = None
    commands: list[ChatCommand] = Field(default_factory=list)
    limits: ChatLimits = Field(default_factory=ChatLimits)

    def command(self, command_id: str) -> ChatCommand | None:
        return next((c for c in self.commands if c.id == command_id), None)

    def enabled_commands(self) -> list[ChatCommand]:
        return [c for c in self.commands if c.enabled]


def _format(exc: ValidationError) -> list[str]:
    out = []
    for err in exc.errors():
        loc = ".".join(str(p) for p in err["loc"])
        msg = err["msg"].removeprefix("Value error, ")
        out.append(f"{loc}: {msg}" if loc else msg)
    return out


def parse_chat_config(data: Any) -> ChatConfig:
    """The plain document as a config; raises ChatConfigError with every problem found."""
    if data is None:
        return ChatConfig()
    if not isinstance(data, dict):
        raise ChatConfigError(["ожидается словарь с commands и limits"])
    if "prompts" in data:
        raise ChatConfigError(
            [
                "раздел prompts переехал в prompts.yaml (va prompts migrate); "
                "в chat.yaml только команды"
            ]
        )
    try:
        config = ChatConfig.model_validate(data)
    except ValidationError as exc:
        raise ChatConfigError(_format(exc)) from exc
    errors: list[str] = []
    seen: set[str] = set()
    for command in config.commands:
        if command.id in seen:
            errors.append(f"commands: повторяется id {command.id!r}")
        seen.add(command.id)
    for command in config.commands:
        where = f"commands.{command.id}"
        if command.id in RESERVED_IDS:
            errors.append(f"{where}: id зарезервирован")
        if command.kind == "prompt":
            if not command.prompt:
                errors.append(f"{where}: для kind=prompt нужен prompt")
        else:
            if command.prompt is not None:
                errors.append(f"{where}: у фича-команды не задаётся prompt")
            if command.context:
                errors.append(f"{where}: у фича-команды не задаётся context")
        if command.kind != "cover_letter" and command.lang != "auto":
            errors.append(f"{where}: lang — только у kind=cover_letter")
        if len(command.context) > 3:
            errors.append(f"{where}: context — не больше трёх блоков")
        if len(set(command.context)) != len(command.context):
            errors.append(f"{where}: context — блоки не повторяются")
    if config.default_preset is not None and not config.default_preset.strip():
        errors.append("default_preset: пустой id")
    if errors:
        raise ChatConfigError(errors)
    return config


def command_data(command: ChatCommand) -> dict[str, Any]:
    """The short form of a command as the file keeps it."""
    data: dict[str, Any] = {"id": command.id, "kind": command.kind}
    if command.name:
        data["name"] = command.name
    if command.description:
        data["description"] = command.description
    if command.prompt:
        data["prompt"] = command.prompt
    if command.context:
        data["context"] = list(command.context)
    if not command.history:
        data["history"] = False
    if command.preset:
        data["preset"] = command.preset
    if command.lang != "auto":
        data["lang"] = command.lang
    if not command.enabled:
        data["enabled"] = False
    return data


def config_data(config: ChatConfig) -> dict[str, Any]:
    data: dict[str, Any] = {
        "commands": [command_data(c) for c in config.commands],
        "limits": config.limits.model_dump(),
    }
    if config.default_preset:
        data["default_preset"] = config.default_preset
    return data


def prompt_uses(config: ChatConfig) -> list[Use]:
    """The commands that choose a prompt from the library (spec 050 §4.4)."""
    return [
        Use(c.prompt, label=f"commands.{c.id}")
        for c in config.commands
        if c.kind == "prompt" and c.prompt
    ]


def validate_prompts(config: ChatConfig, library: Library) -> list[str]:
    return library.check_uses(prompt_uses(config))

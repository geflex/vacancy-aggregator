"""Parsing of the chat input and the built-in commands (spec 045 §4.4, §4.5). Pure."""

import re
from dataclasses import dataclass

from vacancy_aggregator.chat.config import ChatCommand

# A command only at the very beginning: `/id` or `/id text`; `text /id` is a free request.
COMMAND_RE = re.compile(r"^/([a-z0-9][a-z0-9_.-]*)(?:\s+([\s\S]*))?$")

CLEAR = "clear"
HELP = "help"
MEMORY = "memory"
PROFILE_EXTRA = "profile-extra"
BUILTIN = (CLEAR, HELP, MEMORY, PROFILE_EXTRA)

CLEAR_TEXT = "Контекст очищен"
HELP_TITLE = "Доступные команды"
MEMORY_TEXT = "Память"
PROFILE_EXTRA_TEXT = "Дополнительные сведения профиля"
EDITOR_TARGETS: dict[str, str] = {MEMORY: "memory", PROFILE_EXTRA: "profile-extra"}
EDITOR_TEXTS: dict[str, str] = {MEMORY: MEMORY_TEXT, PROFILE_EXTRA: PROFILE_EXTRA_TEXT}


@dataclass(frozen=True)
class Parsed:
    command_id: str
    text: str


def parse_input(content: str) -> Parsed | None:
    """`/id` and `/id text` -> the command; anything else -> None (a free request)."""
    match = COMMAND_RE.match(content.strip())
    if match is None:
        return None
    return Parsed(match.group(1), (match.group(2) or "").strip())


def help_text(commands: list[ChatCommand]) -> str:
    """The note of `/help`: the enabled commands with their descriptions."""
    lines = [HELP_TITLE, ""]
    for command in commands:
        description = f" — {command.description}" if command.description else ""
        lines.append(f"/{command.id} · {command.title}{description}")
    lines += [
        "",
        f"/{CLEAR} — очистить контекст (история остаётся видимой)",
        f"/{HELP} — этот список команд",
        f"/{MEMORY} — открывает редактор памяти",
        f"/{PROFILE_EXTRA} — открывает редактор дополнительных сведений профиля",
    ]
    return "\n".join(lines)

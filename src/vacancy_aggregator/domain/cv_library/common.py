"""Kinds and paging of the resume library (spec 016)."""

import hashlib
from typing import Literal

Kind = Literal["variant", "document", "snapshot", "file"]
PAGE_SIZE = 100
RECENT_APPLICATIONS = 20  # listed in a row's tooltip (spec 016 §5.3)


def sha256_of(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


OLD_LEVELS = ("junior", "middle", "senior", "lead")  # a file's level before spec 031


def note_with_level(note: str | None, level: object) -> str | None:
    """A file's old level goes to its note (spec 031 §7)."""
    if level not in OLD_LEVELS:
        return note
    line = f"Уровень: {level}"
    return f"{note.rstrip()}\n{line}" if note and note.strip() else line

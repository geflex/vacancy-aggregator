"""The user's memory and extra profile facts (spec 053 §5): one row, its budgets and its clean text.

Memory is the user's own instructions for every chat and artifact; the extra profile is data for
some of them. Both live in one row, separate from the resume profile (spec 009). Every request
reads the row again: a saved change works from the next request, past snapshots are not rewritten.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.db.models import UserLlmContext

MEMORY_CHARS = 4000
PROFILE_EXTRA_CHARS = 6000
DOCUMENT_MAX = 100_000
TRUNCATED = "\n\n…(обрезано)"

USAGE_KEYS = ("chats", "cover_letter", "tailor", "interview")
DEFAULT_USAGE: dict[str, bool] = dict.fromkeys(USAGE_KEYS, True)


class LlmContextStale(Exception):
    """The document was saved after it was opened (HTTP 409)."""


class LlmContextInvalid(Exception):
    """The document or its usage does not fit the rules (HTTP 422)."""


@dataclass(frozen=True)
class Usage:
    """Where the extra profile is mixed in (spec 053 §5)."""

    chats: bool = True
    cover_letter: bool = True
    tailor: bool = True
    interview: bool = True

    def as_dict(self) -> dict[str, bool]:
        return {key: getattr(self, key) for key in USAGE_KEYS}

    def enabled(self, key: str) -> bool:
        return bool(self.as_dict().get(key, False))

    @classmethod
    def parse(cls, value: Any) -> "Usage":
        if isinstance(value, Usage):
            return value
        if not isinstance(value, dict):
            raise LlmContextInvalid("usage: ожидается объект с четырьмя галочками")
        unknown = sorted(set(value) - set(USAGE_KEYS))
        if unknown:
            raise LlmContextInvalid(f"usage: неизвестные ключи {', '.join(unknown)}")
        for key, item in value.items():
            if not isinstance(item, bool):
                raise LlmContextInvalid(f"usage.{key}: ожидается true или false")
        return cls(**{key: bool(value.get(key, True)) for key in USAGE_KEYS})


@dataclass(frozen=True)
class LlmContext:
    """A read of the row: the texts, the switch, the checkboxes and the version."""

    memory: str
    memory_enabled: bool
    profile_extra: str
    usage: Usage
    version: int
    updated_at: datetime | None = None

    def memory_text(self) -> str | None:
        """The memory to send; None when it is off or empty."""
        if not self.memory_enabled:
            return None
        return self.memory.strip() or None

    def profile_extra_text(self, key: str = "chats") -> str | None:
        """The extra profile for one use; None when its box is off or the text is empty."""
        if not self.usage.enabled(key):
            return None
        return self.profile_extra.strip() or None

    def effective_memory(self) -> str | None:
        """The memory for a feature prompt: cut to `MEMORY_CHARS` with a note."""
        return clean(self.memory_text(), MEMORY_CHARS)[0]

    def effective_profile_extra(self, key: str = "chats") -> str | None:
        """The extra profile for a feature prompt: cut with a note."""
        return clean(self.profile_extra_text(key), PROFILE_EXTRA_CHARS)[0]


def clean(text: str | None, limit: int) -> tuple[str | None, bool]:
    """The text without the ends; cut to `limit` with «…(обрезано)» when it is longer."""
    body = (text or "").strip()
    if not body:
        return None, False
    if len(body) <= limit:
        return body, False
    return body[:limit].rstrip() + TRUNCATED, True


def _out(row: UserLlmContext) -> LlmContext:
    return LlmContext(
        memory=row.memory or "",
        memory_enabled=bool(row.memory_enabled),
        profile_extra=row.profile_extra or "",
        usage=Usage.parse(row.usage or DEFAULT_USAGE),
        version=row.version,
        updated_at=row.updated_at,
    )


async def _row(session: AsyncSession) -> UserLlmContext:
    row = await session.get(UserLlmContext, 1)
    if row is None:
        await session.execute(
            insert(UserLlmContext).values(id=1, usage=DEFAULT_USAGE).on_conflict_do_nothing()
        )
        row = await session.get(UserLlmContext, 1)
    assert row is not None
    return row


async def get(session: AsyncSession) -> LlmContext:
    """The document; an empty one is created on first read (spec 053 §5)."""
    return _out(await _row(session))


async def update(
    session: AsyncSession,
    *,
    memory: str,
    memory_enabled: bool,
    profile_extra: str,
    usage: Usage | dict[str, Any],
    version: int,
) -> LlmContext:
    """Save the document: a stale version is a 409, the version grows (spec 053 §6)."""
    row = await _row(session)
    if version != row.version:
        raise LlmContextStale
    for name, text in (("память", memory), ("доп. сведения", profile_extra)):
        if len(text) > DOCUMENT_MAX:
            raise LlmContextInvalid(f"{name}: больше {DOCUMENT_MAX} символов")
    row.memory = memory.strip()
    row.memory_enabled = bool(memory_enabled)
    row.profile_extra = profile_extra.strip()
    row.usage = Usage.parse(usage).as_dict()
    row.version += 1
    row.updated_at = datetime.now(UTC)
    await session.flush()
    return _out(row)


def as_dict(context: LlmContext) -> dict[str, Any]:
    return {
        "memory": context.memory,
        "memory_enabled": context.memory_enabled,
        "profile_extra": context.profile_extra,
        "usage": context.usage.as_dict(),
        "version": context.version,
        "updated_at": context.updated_at,
    }


def limits() -> dict[str, int]:
    return {"memory_chars": MEMORY_CHARS, "profile_extra_chars": PROFILE_EXTRA_CHARS}

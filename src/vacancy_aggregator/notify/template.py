"""Rendering a notification template and splitting it for Telegram (spec 039 §5)."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta

from vacancy_aggregator.config.templates import make_environment, visible_text
from vacancy_aggregator.domain.notification_context import (
    NotificationContext,
    NotificationVacancy,
    RunInfo,
    SetBlock,
    Totals,
)

MAX_LENGTH = 4096

_TAG = re.compile(r"<(/?)([a-zA-Z][a-zA-Z0-9:-]*)([^>]*)>")
_VOID = {
    "br",
    "hr",
    "img",
    "input",
    "meta",
    "link",
    "wbr",
    "area",
    "base",
    "col",
    "embed",
    "param",
    "source",
    "track",
}


def render(template: str, context: NotificationContext) -> str:
    """The template with the prepared context; raises `jinja2.TemplateError` on a broken one."""
    return make_environment().from_string(template).render(**vars(context))


def is_empty(text: str) -> bool:
    """No visible characters: nothing is sent (spec 039 §5.5)."""
    return not visible_text(text)


def _stack_after(stack: list[tuple[str, str]], line: str) -> list[tuple[str, str]]:
    out = list(stack)
    for match in _TAG.finditer(line):
        closing, raw_name, attrs = match.groups()
        name = raw_name.lower()
        if closing:
            for index in range(len(out) - 1, -1, -1):
                if out[index][0] == name:
                    del out[index:]
                    break
        elif not attrs.rstrip().endswith("/") and name not in _VOID:
            out.append((name, match.group(0)))
    return out


def _closing(stack: list[tuple[str, str]]) -> str:
    return "".join(f"</{tag}>" for tag, _ in reversed(stack))


def _opening(stack: list[tuple[str, str]]) -> str:
    return "".join(opening for _, opening in stack)


def _shorten(line: str, limit: int) -> str:
    if limit <= 0:
        return ""
    return line if len(line) <= limit else f"{line[: limit - 1]}…"


def split_message(text: str, limit: int = MAX_LENGTH) -> list[str]:
    """Parts of at most `limit` characters, by lines, with HTML tags closed and reopened.

    A `<b>` spanning several lines is closed at the end of a part and opened again in the next
    (spec 039 §5.5); a line longer than a part is shortened with «…».
    """
    parts: list[str] = []
    stack: list[tuple[str, str]] = []
    current = ""
    for raw in text.split("\n"):
        trial = _stack_after(stack, raw)
        if len(raw) + len(_closing(trial)) > limit:
            raw = _shorten(raw, limit - len(_closing(stack)))
            trial = _stack_after(stack, raw)
        candidate = f"{current}\n{raw}" if current else raw
        if current and len(candidate) + len(_closing(trial)) > limit:
            parts.append(current + _closing(stack))
            current = _opening(stack)
            candidate = f"{current}{raw}"
            if len(candidate) + len(_closing(trial)) > limit:
                raw = _shorten(raw, limit - len(current) - len(_closing(trial)))
                trial = _stack_after(stack, raw)
                candidate = f"{current}{raw}"
        current = candidate
        stack = trial
    parts.append(current + _closing(stack))
    return [part for part in parts if part] or [""]


def _vacancy(
    vacancy_id: int,
    title: str,
    *,
    company: str | None = "Acme",
    salary: str | None = "от 2 000 USD",
    url: str | None = "https://example.com/vacancy",
    kind: str = "new",
    score: int | None = 87,
    position: int = 0,
) -> NotificationVacancy:
    now = datetime.now(UTC)
    return NotificationVacancy(
        vacancy_id=vacancy_id,
        kind=kind,
        title=title,
        url=url,
        company=company,
        salary=salary,
        source_id="hh",
        source_name="hh.ru",
        auto_linked=False,
        reason="none",
        published_at=now,
        first_seen_at=now - timedelta(hours=2),
        changed_at=now - timedelta(hours=2),
        position=position,
        score=score,
    )


def synthetic_context(kind: str = "run") -> NotificationContext:
    """Built-in data for the preview without a database (spec 039 §7.1)."""
    now = datetime.now(UTC)
    items = [
        _vacancy(1, "Python-разработчик", position=0),
        _vacancy(2, "Senior Data Engineer", salary="3 500–4 500 EUR", score=None, position=1),
        _vacancy(3, "Backend-разработчик (FastAPI)", company=None, score=74, position=2),
    ]
    run = RunInfo(
        id=1,
        source_id="hh",
        source_name="hh.ru",
        status="success",
        trigger="schedule",
        created=3,
        updated=1,
        returned=0,
        auto_linked=1,
        hidden_language=0,
        deleted_language=0,
        error=None,
        finished_at=now,
    )
    updated = [_vacancy(4, "Разработчик Python", company="Data Lab", kind="updated", score=None)]
    returned = [_vacancy(5, "Python-инженер", company="Cloud", kind="returned", score=None)]
    return NotificationContext(
        kind=kind,
        runs=[run],
        new_sets=[
            SetBlock(
                id=None,
                name="Все",
                count=4,
                available=3,
                max_items=10,
                items=items,
            )
        ],
        updated=updated,
        returned=returned,
        not_in_sets=[],
        totals=Totals(
            new=3,
            updated=1,
            returned=1,
            auto_linked=1,
            hidden_language=0,
            deleted_language=0,
            not_in_sets=0,
        ),
        warnings=[],
        errors=[],
        period_start=now - timedelta(days=1) if kind == "digest" else None,
        period_end=now if kind == "digest" else None,
        now=now,
    )

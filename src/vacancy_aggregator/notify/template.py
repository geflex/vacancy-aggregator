"""Rendering a notification template and splitting it for Telegram (spec 039 §5)."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any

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


class SyntheticSample(StrEnum):
    """A set of built-in preview data (spec 041 §4)."""

    full = "full"
    many = "many"
    failures = "failures"
    empty = "empty"


DEFAULT_SAMPLE = SyntheticSample.full
_UNSET: Any = object()


def _run(
    run_id: int,
    *,
    now: datetime,
    source_id: str = "hh",
    source_name: str = "hh.ru",
    status: str = "success",
    trigger: str = "schedule",
    created: int = 0,
    updated: int = 0,
    returned: int = 0,
    auto_linked: int = 0,
    hidden_language: int = 0,
    deleted_language: int = 0,
    error: str | None = None,
    finished_at: Any = _UNSET,
) -> RunInfo:
    finished = now if finished_at is _UNSET else finished_at
    return RunInfo(
        id=run_id,
        source_id=source_id,
        source_name=source_name,
        status=status,
        trigger=trigger,
        created=created,
        updated=updated,
        returned=returned,
        auto_linked=auto_linked,
        hidden_language=hidden_language,
        deleted_language=deleted_language,
        error=error,
        finished_at=finished,
    )


def _vacancy(
    vacancy_id: int | None,
    title: str,
    *,
    now: datetime,
    company: str | None = "Acme",
    salary: str | None = "от 2 000 USD",
    url: str | None = "https://example.com/vacancy",
    kind: str = "new",
    score: int | None = 87,
    position: int = 0,
    auto_linked: bool = False,
    reason: str = "none",
    source_id: str = "hh",
    source_name: str = "hh.ru",
    published_at: Any = _UNSET,
    first_seen_at: Any = _UNSET,
    changed_at: Any = _UNSET,
) -> NotificationVacancy:
    published = now if published_at is _UNSET else published_at
    first = now - timedelta(hours=2) if first_seen_at is _UNSET else first_seen_at
    changed = first if changed_at is _UNSET else changed_at
    return NotificationVacancy(
        vacancy_id=vacancy_id,
        kind=kind,
        title=title,
        url=url,
        company=company,
        salary=salary,
        source_id=source_id,
        source_name=source_name,
        auto_linked=auto_linked,
        reason=reason,
        published_at=published,
        first_seen_at=first,
        changed_at=changed,
        position=position,
        score=score,
    )


def _context(kind: str, now: datetime, **data: Any) -> NotificationContext:
    return NotificationContext(
        kind=kind,
        runs=data["runs"],
        new_sets=data["new_sets"],
        updated=data["updated"],
        returned=data["returned"],
        not_in_sets=data["not_in_sets"],
        totals=data["totals"],
        warnings=data["warnings"],
        errors=data["errors"],
        period_start=now - timedelta(days=1) if kind == "digest" else None,
        period_end=now if kind == "digest" else None,
        now=now,
    )


def _full_sample(kind: str, now: datetime) -> NotificationContext:
    """Every kind of event, every `None`-able field and every `not_in_sets` reason."""
    python_items = [
        _vacancy(1, "Python-разработчик", now=now, score=92, position=0),
        _vacancy(
            2,
            "Senior Data Engineer",
            now=now,
            salary="4 000–5 000 EUR",
            score=88,
            position=1,
        ),
        _vacancy(
            3,
            "Backend-разработчик (FastAPI)",
            now=now,
            company=None,
            salary=None,
            score=76,
            position=2,
        ),
        _vacancy(
            4,
            "Python-инженер (удалённо)",
            now=now,
            url=None,
            published_at=None,
            score=None,
            position=3,
        ),
    ]
    all_items = [
        *python_items,
        _vacancy(5, "Разработчик Python", now=now, salary=None, score=None, position=4),
        _vacancy(
            6,
            "Data Platform Engineer",
            now=now,
            company=None,
            salary=None,
            published_at=None,
            score=74,
            position=5,
        ),
        _vacancy(
            7,
            "Стажёр Python",
            now=now,
            url=None,
            salary=None,
            score=None,
            published_at=None,
            first_seen_at=None,
            position=6,
        ),
    ]
    updated = [
        _vacancy(
            11,
            "Разработчик Python",
            now=now,
            company="Data Lab",
            kind="updated",
            salary="до 4 000 USD",
            score=None,
            published_at=now - timedelta(days=3),
            position=0,
        ),
        _vacancy(
            12,
            "ML Engineer",
            now=now,
            company=None,
            salary=None,
            url=None,
            kind="updated",
            score=None,
            published_at=None,
            first_seen_at=None,
            changed_at=now,
            position=1,
        ),
    ]
    returned = [
        _vacancy(
            13,
            "Python-инженер",
            now=now,
            company="Cloud",
            salary=None,
            kind="returned",
            score=None,
            position=0,
        )
    ]
    not_in_sets = [
        _vacancy(
            None,
            "Удалённая вакансия",
            now=now,
            company=None,
            salary=None,
            reason="deleted",
            score=None,
            position=7,
        ),
        _vacancy(101, "Скрыта по языку", now=now, reason="hidden", score=None, position=8),
        _vacancy(
            102,
            "Слинкована автоматически",
            now=now,
            auto_linked=True,
            reason="linked",
            score=None,
            position=9,
        ),
        _vacancy(103, "Отфильтрована набором", now=now, reason="filtered", score=None, position=10),
    ]
    runs = [
        _run(
            1,
            now=now,
            created=7,
            updated=2,
            returned=1,
            auto_linked=1,
            hidden_language=2,
            deleted_language=1,
        ),
        _run(
            2,
            now=now,
            source_id="tg",
            source_name="Telegram",
            status="partial",
            created=4,
            error="Не удалось прочитать 2 страницы: таймаут",
        ),
        _run(
            3,
            now=now,
            source_id="rvc",
            source_name="rvc.global",
            status="failed",
            error="HTTP 503 при загрузке выдачи",
            finished_at=None,
        ),
    ]
    return _context(
        kind,
        now,
        runs=runs,
        new_sets=[
            SetBlock(
                id=1,
                name="Python",
                count=4,
                available=4,
                max_items=3,
                items=python_items,
            ),
            SetBlock(
                id=None,
                name="Все",
                count=7,
                available=3,
                max_items=5,
                items=all_items[4:],
            ),
        ],
        updated=updated,
        returned=returned,
        not_in_sets=not_in_sets,
        totals=Totals(
            new=11,
            updated=2,
            returned=1,
            auto_linked=1,
            hidden_language=2,
            deleted_language=1,
            not_in_sets=4,
        ),
        warnings=[runs[1]],
        errors=[runs[2]],
    )


def _many_sample(kind: str, now: datetime) -> NotificationContext:
    """Enough vacancies to go far past the default limits."""
    all_items = [
        _vacancy(
            1_000 + index,
            f"Python-разработчик №{index + 1}",
            now=now,
            company=None if index % 7 == 0 else f"Компания {index % 12 + 1}",
            salary=None if index % 5 == 0 else f"{2 + index % 4} 000 USD",
            score=None if index % 6 == 0 else 95 - index % 40,
            position=index,
        )
        for index in range(60)
    ]
    updated = [
        _vacancy(
            2_000 + index,
            f"Обновлённая вакансия №{index + 1}",
            now=now,
            company=None if index % 4 == 0 else f"Компания {index % 8 + 1}",
            salary=None if index % 3 == 0 else f"{3 + index % 3} 000 USD",
            kind="updated",
            score=None,
            position=index,
        )
        for index in range(20)
    ]
    returned = [
        _vacancy(
            3_000 + index,
            f"Вернувшаяся вакансия №{index + 1}",
            now=now,
            salary=None,
            kind="returned",
            score=None,
            position=index,
        )
        for index in range(10)
    ]
    runs = [
        _run(
            1,
            now=now,
            created=30,
            updated=10,
            returned=5,
            auto_linked=4,
            hidden_language=3,
            deleted_language=2,
        ),
        _run(
            2,
            now=now,
            source_id="talanto",
            source_name="Talanto",
            created=30,
            updated=10,
            returned=5,
            hidden_language=1,
        ),
    ]
    return _context(
        kind,
        now,
        runs=runs,
        new_sets=[
            SetBlock(
                id=1,
                name="Python",
                count=25,
                available=25,
                max_items=10,
                items=all_items[:25],
            ),
            SetBlock(
                id=None,
                name="Все",
                count=60,
                available=35,
                max_items=15,
                items=all_items[25:],
            ),
        ],
        updated=updated,
        returned=returned,
        not_in_sets=[],
        totals=Totals(
            new=60,
            updated=20,
            returned=10,
            auto_linked=4,
            hidden_language=4,
            deleted_language=2,
            not_in_sets=0,
        ),
        warnings=[],
        errors=[],
    )


def _failures_sample(kind: str, now: datetime) -> NotificationContext:
    """Only warnings and errors: to check the «Только сбои» preset."""
    runs = [
        _run(
            1,
            now=now,
            status="partial",
            error="Не удалось прочитать часть выдачи: таймаут",
        ),
        _run(
            2,
            now=now,
            source_id="talanto",
            source_name="Talanto",
            status="busy",
            error="Прогон не завершился за 30 минут",
            finished_at=None,
        ),
        _run(
            3,
            now=now,
            source_id="rvc",
            source_name="rvc.global",
            status="failed",
            error="HTTP 503 при загрузке выдачи",
            finished_at=None,
        ),
        _run(
            4,
            now=now,
            source_id="tg",
            source_name="Telegram",
            status="failed",
            error="Канал не найден",
        ),
    ]
    return _context(
        kind,
        now,
        runs=runs,
        new_sets=[],
        updated=[],
        returned=[],
        not_in_sets=[],
        totals=Totals(),
        warnings=[runs[0], runs[1]],
        errors=[runs[2], runs[3]],
    )


def _empty_sample(kind: str, now: datetime) -> NotificationContext:
    """A quiet run: the template renders to nothing."""
    return _context(
        kind,
        now,
        runs=[_run(1, now=now)],
        new_sets=[],
        updated=[],
        returned=[],
        not_in_sets=[],
        totals=Totals(),
        warnings=[],
        errors=[],
    )


def synthetic_context(
    kind: str = "run", sample: SyntheticSample | str = DEFAULT_SAMPLE
) -> NotificationContext:
    """Built-in data for the preview without a database (spec 039 §7.1, 041 §4)."""
    selected = SyntheticSample(sample)
    now = datetime.now(UTC)
    builders = {
        SyntheticSample.full: _full_sample,
        SyntheticSample.many: _many_sample,
        SyntheticSample.failures: _failures_sample,
        SyntheticSample.empty: _empty_sample,
    }
    return builders[selected](kind, now)

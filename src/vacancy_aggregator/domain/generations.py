"""History of cover-letter generations (spec 015 §5)."""

from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Literal

from sqlalchemy import Select, delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.db.models import LlmGeneration, Vacancy
from vacancy_aggregator.db.session import rowcount

STATUSES = ("running", "done", "stopped", "error")
STALE_AFTER = timedelta(minutes=10)

type Sort = Literal["date", "vacancy", "command", "tokens", "duration", "status", "rating"]
type Order = Literal["asc", "desc"]

# A column's first direction when the order is not given (spec 001 §8.0, 015 §5.2).
FIRST_ORDER: dict[str, Order] = {
    "date": "desc",
    "vacancy": "asc",
    "command": "asc",
    "tokens": "desc",
    "duration": "desc",
    "status": "asc",
    "rating": "desc",
}


class GenerationNotFound(LookupError):
    pass


@dataclass(frozen=True)
class Filters:
    vacancy_id: int | None = None
    command_id: str | None = None
    provider_id: str | None = None
    model: str | None = None
    status: str | None = None
    min_rating: int | None = None
    applied: bool | None = None
    sort: Sort = "date"
    order: Order | None = None  # None — the column's first direction
    limit: int = 50
    offset: int = 0


async def start(session: AsyncSession, **fields: Any) -> LlmGeneration:
    row = LlmGeneration(status="running", **fields)
    session.add(row)
    await session.flush()
    return row


async def finish(
    session: AsyncSession,
    generation_id: int,
    *,
    output: str,
    status: str,
    error: str | None = None,
    input_tokens: int | None = None,
    output_tokens: int | None = None,
    duration_ms: int | None = None,
) -> None:
    await session.execute(
        update(LlmGeneration)
        .where(LlmGeneration.id == generation_id)
        .values(
            output=output,
            status=status,
            error=error,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            duration_ms=duration_ms,
        )
    )


async def stop_stale(session: AsyncSession) -> int:
    """`running` rows left by a process that died mid-stream (plan §2)."""
    result = await session.execute(
        update(LlmGeneration)
        .where(
            LlmGeneration.status == "running",
            LlmGeneration.created_at < func.now() - STALE_AFTER,
        )
        .values(status="stopped")
    )
    return rowcount(result)


def _filtered[*Ts](query: Select[*Ts], f: Filters) -> Select[*Ts]:
    conditions = []
    if f.vacancy_id is not None:
        conditions.append(LlmGeneration.vacancy_id == f.vacancy_id)
    if f.command_id:
        conditions.append(LlmGeneration.command_id == f.command_id)
    if f.provider_id:
        conditions.append(LlmGeneration.provider_id == f.provider_id)
    if f.model:
        conditions.append(LlmGeneration.model == f.model)
    if f.status:
        conditions.append(LlmGeneration.status == f.status)
    if f.min_rating is not None:
        conditions.append(LlmGeneration.rating >= f.min_rating)
    if f.applied is not None:
        conditions.append(LlmGeneration.applied == f.applied)
    return query.where(*conditions)


async def list_(
    session: AsyncSession, f: Filters
) -> tuple[list[tuple[LlmGeneration, str | None]], int]:
    """Rows with the vacancy's title, and the total for the filters."""
    total = await session.scalar(_filtered(select(func.count()).select_from(LlmGeneration), f))
    g = LlmGeneration
    keys: dict[str, list[Any]] = {
        "date": [g.created_at],
        "vacancy": [Vacancy.effective_title],
        "command": [g.command_id, g.model],
        "tokens": [g.input_tokens + g.output_tokens],
        "duration": [g.duration_ms],
        "status": [g.status],
        "rating": [g.rating],
    }
    desc = (f.order or FIRST_ORDER[f.sort]) == "desc"
    # Empty values go last in either direction; ties — the newest first.
    order = [(k.desc() if desc else k.asc()).nulls_last() for k in keys[f.sort]]
    order.append(g.created_at.desc())
    query = (
        _filtered(
            select(LlmGeneration, Vacancy.effective_title).outerjoin(
                Vacancy, Vacancy.id == LlmGeneration.vacancy_id
            ),
            f,
        )
        .order_by(*order, LlmGeneration.id.desc())
        .limit(f.limit)
        .offset(f.offset)
    )
    rows: list[tuple[LlmGeneration, str | None]] = [
        (g, title) for g, title in (await session.execute(query)).all()
    ]
    return rows, total or 0


async def get(session: AsyncSession, generation_id: int) -> tuple[LlmGeneration, str | None]:
    row = (
        await session.execute(
            select(LlmGeneration, Vacancy.effective_title)
            .outerjoin(Vacancy, Vacancy.id == LlmGeneration.vacancy_id)
            .where(LlmGeneration.id == generation_id)
        )
    ).first()
    if row is None:
        raise GenerationNotFound(generation_id)
    return row[0], row[1]


async def rate(
    session: AsyncSession,
    generation_id: int,
    *,
    rating: int | None = None,
    note: str | None = None,
    set_rating: bool = False,
) -> None:
    """`set_rating` — the rating was sent (None clears it)."""
    row = await session.get(LlmGeneration, generation_id)
    if row is None:
        raise GenerationNotFound(generation_id)
    if set_rating:
        if rating is not None and not 1 <= rating <= 5:
            raise ValueError("оценка — от 1 до 5")
        row.rating = rating
    if note is not None:
        row.note = note.strip()
    await session.flush()


async def delete_many(session: AsyncSession, ids: list[int]) -> int:
    result = await session.execute(delete(LlmGeneration).where(LlmGeneration.id.in_(ids)))
    return rowcount(result)


async def mark_applied(session: AsyncSession, generation_id: int, vacancy_id: int) -> None:
    """The letter of this generation went into the application (spec §5.1)."""
    await session.execute(
        update(LlmGeneration)
        .where(LlmGeneration.id == generation_id, LlmGeneration.vacancy_id == vacancy_id)
        .values(applied=True)
    )


@dataclass(frozen=True)
class SummaryRow:
    command_id: str | None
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


async def summary(session: AsyncSession) -> list[SummaryRow]:
    """Per preset and model (spec §5.2): what the ratings say about the parameters."""
    g = LlmGeneration
    done = g.status != "error"
    query = (
        select(
            g.command_id,
            g.provider_id,
            g.model,
            func.count(),
            func.count(g.rating),
            func.avg(g.rating),
            func.avg(g.input_tokens).filter(done),
            func.avg(g.output_tokens).filter(done),
            func.avg(g.duration_ms).filter(g.status == "done"),
            func.count().filter(g.applied),
            func.count().filter(g.status == "error"),
        )
        .where(g.status != "running")
        .group_by(g.command_id, g.provider_id, g.model)
        .order_by(func.count().desc())
    )
    out = []
    for row in (await session.execute(query)).all():
        rating, input_tokens, output_tokens, duration_ms = (
            float(v) if v is not None else None for v in row[5:9]
        )
        out.append(
            SummaryRow(
                row[0],
                row[1],
                row[2],
                row[3],
                row[4],
                rating,
                input_tokens,
                output_tokens,
                duration_ms,
                row[9],
                row[10],
            )
        )
    return out

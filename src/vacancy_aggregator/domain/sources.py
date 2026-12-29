"""Keep the `sources` table in sync with settings.yaml (spec §9); the sources' counters and
runs for the sidebar and the run history (spec §8.1, §8.4)."""

from dataclasses import dataclass

from sqlalchemy import and_, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.config import Settings
from vacancy_aggregator.config.models import MANUAL_SOURCE_ID
from vacancy_aggregator.db.models import FeedView, Run, Source, Vacancy, VacancyGroup
from vacancy_aggregator.domain.feed import position_hidden

CUSTOM_PREFIX = "custom:"
PLATFORM_NAMES = {
    "hh": "hh.ru",
    "talanto": "Talanto",
    "hirify": "Hirify",
    "rvc": "RVC",
    "habr": "Хабр Карьера",
    "geekjob": "GeekJob",
    "getmatch": "getmatch",
    "hirehi": "HireHi",
    "telegraph": "telegra.ph",
    "telegram": "Telegram",
    "manual": "Другой источник",
}


def has_connector(source: Source) -> bool:
    return source.platform != "manual" and not source.platform.startswith(CUSTOM_PREFIX)


async def platforms(session: AsyncSession) -> dict[str, str]:
    rows = await session.execute(
        select(Source.platform, Source.name)
        .where(Source.platform.startswith(CUSTOM_PREFIX))
        .order_by(Source.name)
    )
    return {**PLATFORM_NAMES, **{code: name for code, name in rows}}


# Vacancies created by hand (spec §5.5): not in YAML, never collected.
_MANUAL = {
    "id": MANUAL_SOURCE_ID,
    "platform": "manual",
    "name": "Другой источник",
    "config": {},
    "enabled": True,
}


async def sync_sources(session: AsyncSession, settings: Settings) -> None:
    """Upsert configured sources; sources removed from YAML are disabled, never deleted."""
    ids = [MANUAL_SOURCE_ID]
    rows = [_MANUAL]
    for source in settings.sources:
        ids.append(source.id)
        rows.append(
            {
                "id": source.id,
                "platform": source.platform,
                "name": source.name or source.id,
                "config": source.model_dump(mode="json"),
                "enabled": source.enabled,
            }
        )
    for values in rows:
        stmt = insert(Source).values(**values)
        await session.execute(
            stmt.on_conflict_do_update(
                index_elements=[Source.id],
                set_={k: stmt.excluded[k] for k in ("platform", "name", "config", "enabled")},
            )
        )
    await session.execute(
        update(Source)
        .where(Source.id.not_in(ids), ~Source.platform.startswith(CUSTOM_PREFIX))
        .values(enabled=False)
    )


@dataclass
class SourceStats:
    """What the sidebar shows of the sources (spec §8.1)."""

    sources: list[Source]
    totals: dict[str, int]  # not hidden vacancies
    with_vacancies: set[str]  # any, hidden too
    new_counts: dict[str, int]
    last_runs: dict[str, Run]
    running: set[str]


async def source_stats(session: AsyncSession) -> SourceStats:
    # Hidden vacancies are not counted (spec §8.1), but still keep the manual source listed.
    totals: dict[str, int] = {}
    with_vacancies: set[str] = set()
    for source_id, hidden, count in await session.execute(
        select(Vacancy.source_id, VacancyGroup.hidden, func.count())
        .join(VacancyGroup, VacancyGroup.id == Vacancy.group_id)
        .group_by(Vacancy.source_id, VacancyGroup.hidden)
    ):
        with_vacancies.add(source_id)
        if not hidden:
            totals[source_id] = count
    new_counts = dict(
        (
            await session.execute(
                select(Vacancy.source_id, func.count())
                .outerjoin(FeedView, FeedView.feed_key == func.concat("source:", Vacancy.source_id))
                .where(
                    position_hidden().is_(False),
                    (FeedView.last_viewed_at.is_(None))
                    | (Vacancy.first_seen_at > FeedView.last_viewed_at),
                )
                .group_by(Vacancy.source_id)
            )
        ).all()
    )
    # One-vacancy refreshes are not runs of the source (spec §8.3).
    latest = (
        select(Run.source_id, func.max(Run.id).label("id"))
        .where(~Run.one_vacancy())
        .group_by(Run.source_id)
        .subquery()
    )
    last_runs = {
        r.source_id: r
        for r in await session.scalars(select(Run).join(latest, and_(Run.id == latest.c.id)))
    }
    running = set(
        await session.scalars(
            select(Run.source_id).where(Run.status.in_(("queued", "running")), ~Run.one_vacancy())
        )
    )
    return SourceStats(
        sources=list(await session.scalars(select(Source))),
        totals=totals,
        with_vacancies=with_vacancies,
        new_counts=new_counts,
        last_runs=last_runs,
        running=running,
    )


async def get_run(session: AsyncSession, run_id: int) -> Run | None:
    return await session.get(Run, run_id)


async def recent_runs(session: AsyncSession, source_id: str | None, limit: int) -> list[Run]:
    stmt = select(Run).order_by(Run.id.desc()).limit(limit)
    if source_id:
        stmt = stmt.where(Run.source_id == source_id)
    return list(await session.scalars(stmt))

"""Keep the `sources` table in sync with settings.yaml (spec §9)."""

from sqlalchemy import update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.config import Settings
from vacancy_aggregator.config.models import MANUAL_SOURCE_ID
from vacancy_aggregator.db.models import Source

# Vacancies created by hand (spec §5.5): not in YAML, never collected.
_MANUAL = {
    "id": MANUAL_SOURCE_ID,
    "platform": "manual",
    "name": "Вручную",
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
    await session.execute(update(Source).where(Source.id.not_in(ids)).values(enabled=False))

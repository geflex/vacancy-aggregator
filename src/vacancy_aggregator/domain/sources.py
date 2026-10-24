"""Keep the `sources` table in sync with settings.yaml (spec §9)."""

from sqlalchemy import update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.config import Settings
from vacancy_aggregator.db.models import Source


async def sync_sources(session: AsyncSession, settings: Settings) -> None:
    """Upsert configured sources; sources removed from YAML are disabled, never deleted."""
    ids = []
    for source in settings.sources:
        ids.append(source.id)
        values = {
            "id": source.id,
            "platform": source.platform,
            "name": source.name or source.id,
            "config": source.model_dump(mode="json"),
            "enabled": source.enabled,
        }
        stmt = insert(Source).values(**values)
        await session.execute(
            stmt.on_conflict_do_update(
                index_elements=[Source.id],
                set_={k: stmt.excluded[k] for k in ("platform", "name", "config", "enabled")},
            )
        )
    # An empty NOT IN is rendered as "true" by SQLAlchemy: everything gets disabled.
    await session.execute(update(Source).where(Source.id.not_in(ids)).values(enabled=False))

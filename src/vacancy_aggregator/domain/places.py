"""The places registry against the stored vacancies (spec 022 §2.2, §4.3, §5)."""

from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.db.models import Vacancy
from vacancy_aggregator.domain import position_sync
from vacancy_aggregator.domain.source_metadata import PLATFORM_COUNTRY_KEYS
from vacancy_aggregator.places import PlaceRegistry, derive_place
from vacancy_aggregator.skills.registry import key


async def rename_manual(session: AsyncSession, old: str, new: str) -> int:
    """Manual `place` and `remote_country` values follow a renamed node (spec 022 §2.2, 043 §3.5):
    the user's own edit."""
    changed = 0
    rows = await session.scalars(
        select(Vacancy).where(
            or_(
                Vacancy.manual_metadata["place"].is_not(None),
                Vacancy.manual_metadata["remote_country"].is_not(None),
            )
        )
    )
    for vacancy in rows:
        manual = vacancy.manual_metadata or {}
        updated: dict[str, list[Any]] = {}
        for field in ("place", "remote_country"):
            values = manual.get(field)
            if not isinstance(values, list) or not any(key(str(v)) == key(old) for v in values):
                continue
            updated[field] = list(
                dict.fromkeys(new if key(str(v)) == key(old) else v for v in values)
            )
        if not updated:
            continue
        vacancy.manual_metadata = {**manual, **updated}
        position_sync.touch(session, vacancy)
        changed += 1
    await position_sync.apply(session)
    return changed


def _strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    return [v for v in value if isinstance(v, str)] if isinstance(value, list) else []


async def unmatched_texts(session: AsyncSession, registry: PlaceRegistry) -> list[str]:
    """Location texts the registry does not recognize, once per vacancy."""
    md = Vacancy.effective_metadata
    rows = await session.execute(
        select(md["location"], *(md[k] for k in PLATFORM_COUNTRY_KEYS)).where(
            md.has_key("location") | md.has_key(PLATFORM_COUNTRY_KEYS[0])
        )
    )
    texts: list[str] = []
    for location, *countries in rows.all():
        countries = [c for value in countries for c in _strings(value)]
        # Once per vacancy: the count is of vacancies.
        texts += dict.fromkeys(derive_place(_strings(location), countries, registry).unmatched)
    return texts

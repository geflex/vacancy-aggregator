"""Storing collected vacancies by the merge rules of spec §5.3."""

import hashlib
import logging
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import ColumnElement, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from vacancy_aggregator.config.models import DedupSettings
from vacancy_aggregator.db.models import Exclusion, Vacancy
from vacancy_aggregator.domain import position_sync, revisions
from vacancy_aggregator.domain.autolink import auto_link
from vacancy_aggregator.domain.same_page import link_same_page
from vacancy_aggregator.extract import extract_metadata
from vacancy_aggregator.places import PlaceRegistry, current_places, derive_place
from vacancy_aggregator.similarity.search import index_vacancy, store_similar
from vacancy_aggregator.skills import Registry, current_registry
from vacancy_aggregator.skills.registry import key
from vacancy_aggregator.specializations import SpecializationRegistry, current_specializations
from vacancy_aggregator.vacancy import NormalizedVacancy

log = logging.getLogger(__name__)

UpsertStatus = Literal["created", "updated", "unchanged"]

# Columns rewritten from the platform; a change in any of them counts as "updated".
_CONTENT_FIELDS = (
    "title",
    "url",
    "description_text",
    "description_html",
    "published_at",
    "source_metadata",
    "metadata_origin",
    "is_archived",
    "followed_url",
    "platform_skills",
)


@dataclass(frozen=True)
class UpsertResult:
    status: UpsertStatus
    vacancy_id: int
    auto_linked: bool = False  # spec 004 §3.2


def _is_empty(value: Any) -> bool:
    return value is None or value == "" or value == []


def build_source_metadata(
    platform: dict[str, Any], extracted: dict[str, Any], registry: Registry | None = None
) -> tuple[dict[str, Any], dict[str, str]]:
    """Platform data wins; extracted values only fill empty fields (spec §3.5).

    Skills are the exception (spec 007 §3): the platform's names become canonical, and skills
    found in the text are added after them marked `extracted`.
    """
    registry = registry if registry is not None else current_registry()
    platform = dict(platform)
    if platform.get("skills"):
        platform["skills"] = registry.normalize_skills(platform["skills"])
    found = [{"name": n} for n in extracted.get("skills") or []]
    extracted = {k: v for k, v in extracted.items() if k != "skills"}
    metadata = {k: v for k, v in platform.items() if not _is_empty(v)}
    origin = dict.fromkeys(metadata, "platform")
    for name, value in extracted.items():
        if name not in metadata and not _is_empty(value):
            metadata[name] = value
            origin[name] = "extracted"
    if "skills" in metadata:
        have = {key(s["name"]) for s in metadata["skills"]}
        added = [{**s, "extracted": True} for s in found if key(s["name"]) not in have]
        if added:
            metadata["skills"] = [*metadata["skills"], *added]
    elif found:
        metadata["skills"], origin["skills"] = found, "extracted"
    return metadata, origin


# Platform keys with a country (a code or a name) of the vacancy (spec 022 §3.1 p.2).
PLATFORM_COUNTRY_KEYS = ("hh.country",)


def apply_place(
    metadata: dict[str, Any],
    origin: dict[str, Any],
    manual: dict[str, Any] | None,
    places: PlaceRegistry | None = None,
) -> None:
    """`place` from the effective location (spec 022 §3.1): the manual one if set, else the
    platform's/extracted; plus the platform's country. In place, into the source metadata."""
    places = places if places is not None else current_places()
    manual = manual or {}
    location = manual["location"] if "location" in manual else metadata.get("location")
    if isinstance(location, str):
        location = [location]
    countries = [
        c
        for value in (metadata.get(k) for k in PLATFORM_COUNTRY_KEYS)
        for c in (value if isinstance(value, list) else [value])
        if isinstance(c, str)
    ]
    derived = derive_place(location or [], countries, places)
    metadata.pop("place", None)
    origin.pop("place", None)
    if derived.place:
        metadata["place"] = derived.place
        origin["place"] = derived.origin or "extracted"


def platform_skill_names(metadata: dict[str, Any]) -> list[str] | None:
    """The platform's own skill names, kept to normalize again later (spec 007 §3.3)."""
    names = [s["name"] for s in metadata.get("skills") or [] if s.get("name")]
    return names or None


async def upsert_vacancy(
    session: AsyncSession,
    source_id: str,
    item: NormalizedVacancy,
    extracted: dict[str, Any] | None = None,
    dedup: DedupSettings | None = None,
    revision: revisions.RevisionOrigin | None = None,
) -> UpsertResult:
    """Insert or update by (source_id, external_id). `manual_metadata` is never written here.

    With `dedup`, a new or changed text gets its similar pairs stored, and a new vacancy may be
    auto-linked (spec 004 §2, §3.2). With `revision`, what the platform changed is kept as a
    revision (spec 028); the item's input data are stored either way.
    """
    registry, places = current_registry(), current_places()
    version = extraction_version(registry, current_specializations(), places)
    metadata, origin = build_source_metadata(item.metadata, extracted or {}, registry)
    now = datetime.now(UTC)
    new_values: dict[str, Any] = {
        "title": item.title,
        "url": item.url,
        "description_text": item.description_text,
        "description_html": item.description_html,
        "published_at": item.published_at,
        "source_metadata": metadata,
        "metadata_origin": origin,
        "is_archived": item.is_archived,
        "followed_url": item.followed_url,
        "platform_skills": platform_skill_names(item.metadata),
    }

    existing = await session.scalar(
        select(Vacancy)
        .where(Vacancy.source_id == source_id, Vacancy.external_id == item.external_id)
        .with_for_update()
    )
    apply_place(metadata, origin, existing.manual_metadata if existing else None, places)
    if existing is None:
        vacancy = Vacancy(
            source_id=source_id,
            external_id=item.external_id,
            raw=item.raw,
            first_seen_at=now,
            last_seen_at=now,
            updated_at=now,
            skills_version=version,
            **new_values,
        )
        position_sync.new_vacancy(session, vacancy)
        await position_sync.apply(session)
        if item.inputs is not None:
            await revisions.save_inputs(session, vacancy.id, item.inputs)
        await index_vacancy(session, vacancy.id)
        # The same page added by a link (spec 023 §3.1): a confirmed link, no auto link needed.
        same_page = await link_same_page(session, vacancy.id)
        linked = False
        if dedup is not None:
            await store_similar(session, vacancy.id, dedup)
            if not same_page:
                linked = await auto_link(session, vacancy.id, dedup)
        await position_sync.apply(session)
        return UpsertResult("created", vacancy.id, linked)

    changed = any(getattr(existing, f) != new_values[f] for f in _CONTENT_FIELDS)
    text_changed = (existing.title, existing.description_text) != (
        item.title,
        item.description_text,
    )
    if revision is not None:
        await revisions.record(session, existing, item, revision, now)
    if item.inputs is not None:
        await revisions.save_inputs(session, existing.id, item.inputs)
    existing.last_seen_at = now
    existing.raw = item.raw
    existing.skills_version = version
    if changed:
        for key, value in new_values.items():
            setattr(existing, key, value)
        existing.updated_at = now
        position_sync.touch(session, existing)
    await position_sync.apply(session)
    if text_changed:
        await index_vacancy(session, existing.id)
        if dedup is not None:
            await store_similar(session, existing.id, dedup)
    return UpsertResult("updated" if changed else "unchanged", existing.id)


async def find(session: AsyncSession, vacancy_id: int) -> Vacancy | None:
    return await session.get(Vacancy, vacancy_id)


async def excluded_ids(
    session: AsyncSession, source_id: str, external_ids: Iterable[str]
) -> set[str]:
    ids = list(external_ids)
    if not ids:
        return set()
    rows = await session.scalars(
        select(Exclusion.external_id).where(
            Exclusion.source_id == source_id, Exclusion.external_id.in_(ids)
        )
    )
    return set(rows)


async def is_known(session: AsyncSession, source_id: str, external_id: str) -> bool:
    """Already stored or excluded — lets connectors stop paging early.

    A stored vacancy without a description counts as unknown: the connector opens it again and
    the upsert completes it (e.g. pages where the description failed to load).
    """
    stmt = select(
        or_(
            exists().where(
                Vacancy.source_id == source_id,
                Vacancy.external_id == external_id,
                Vacancy.description_text.is_not(None),
            ),
            exists().where(Exclusion.source_id == source_id, Exclusion.external_id == external_id),
        )
    )
    return bool(await session.scalar(stmt))


def extraction_version(
    registry: Registry,
    specializations: SpecializationRegistry,
    places: PlaceRegistry | None = None,
) -> str:
    """Of the dictionaries the metadata is extracted with: skills (spec 007 §3.3),
    specializations (spec 013 §3) and places (spec 022 §3.3); in `vacancies.skills_version`."""
    places = places if places is not None else current_places()
    data = f"{registry.version}:{specializations.version}:{places.version}"
    return hashlib.sha256(data.encode()).hexdigest()[:16]


def reextract_one(
    vacancy: Vacancy,
    registry: Registry,
    specializations: SpecializationRegistry | None = None,
    places: PlaceRegistry | None = None,
) -> bool:
    """Re-run the extractor over a stored vacancy, keeping platform-provided fields as is;
    skills — from the platform's own names (spec 007 §3.3). True if the metadata changed."""
    platform = {
        k: v
        for k, v in vacancy.source_metadata.items()
        if vacancy.metadata_origin.get(k, "platform") == "platform" and k != "skills"
    }
    if vacancy.platform_skills:  # platforms give names only (spec §5.2)
        platform["skills"] = [{"name": n} for n in vacancy.platform_skills]
    own = [u for u in [platform.get("tg.channel")] if u]
    text = f"{vacancy.title}\n{vacancy.description_text or ''}"
    specializations = specializations or current_specializations()
    places = places if places is not None else current_places()
    extracted = extract_metadata(
        text,
        ignore_usernames=own,
        registry=registry,
        specializations=specializations,
        places=places,
    )
    metadata, origin = build_source_metadata(platform, extracted, registry)
    apply_place(metadata, origin, vacancy.manual_metadata, places)
    vacancy.skills_version = extraction_version(registry, specializations, places)
    if metadata != vacancy.source_metadata or origin != vacancy.metadata_origin:
        vacancy.source_metadata, vacancy.metadata_origin = metadata, origin
        return True
    return False


async def reextract(session: AsyncSession, source_id: str | None = None) -> int:
    """`va extract`: re-extract stored vacancies with the current registry."""
    registry, specializations = current_registry(), current_specializations()
    places = current_places()
    stmt = select(Vacancy)
    if source_id is not None:
        stmt = stmt.where(Vacancy.source_id == source_id)
    rows = await session.scalars(stmt)
    changed = [v for v in rows if reextract_one(v, registry, specializations, places)]
    position_sync.touch(session, *changed)
    await position_sync.apply(session)
    return len(changed)


REEXTRACT_BATCH = 200


def skills_stale(version: str) -> ColumnElement[bool]:
    """Extracted with another `extraction_version` (spec 007 §3.3, 013 §3, 022 §3.3)."""
    return Vacancy.skills_version.is_distinct_from(version)


async def reextract_stale(
    sessionmaker: async_sessionmaker[AsyncSession],
    registry: Callable[[], Registry],
    specializations: Callable[[], SpecializationRegistry] = current_specializations,
    places: Callable[[], PlaceRegistry] = current_places,
) -> tuple[int, int]:
    """Re-extract vacancies stale against the registries, in batches of their own transactions.

    `registry`, `specializations` are getters: a new version applies from the next batch, and
    the vacancies done with the old one become stale again. Returns (processed, changed); does
    nothing while another process holds the `skills` lock.
    """
    lock_key = func.hashtext("skills")
    processed = changed = 0
    async with sessionmaker() as lock_session:
        conn = await lock_session.connection(execution_options={"isolation_level": "AUTOCOMMIT"})
        if not await conn.scalar(select(func.pg_try_advisory_lock(lock_key))):
            return 0, 0
        try:
            while True:
                current, specs, places_now = registry(), specializations(), places()
                async with sessionmaker.begin() as session:
                    batch = list(
                        await session.scalars(
                            select(Vacancy)
                            .where(skills_stale(extraction_version(current, specs, places_now)))
                            .order_by(Vacancy.id)
                            .limit(REEXTRACT_BATCH)
                            .with_for_update(skip_locked=True)  # being collected right now
                        )
                    )
                    if not batch:
                        return processed, changed
                    done = [v for v in batch if reextract_one(v, current, specs, places_now)]
                    position_sync.touch(session, *done)
                    await position_sync.apply(session)
                    changed += len(done)
                    processed += len(batch)
        finally:
            await conn.scalar(select(func.pg_advisory_unlock(lock_key)))

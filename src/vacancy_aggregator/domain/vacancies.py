"""Storing collected vacancies by the merge rules of spec §5.3."""

import hashlib
import logging
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import ColumnElement, and_, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from vacancy_aggregator.config.models import (
    DedupSettings,
    HidingSettings,
    VacancyLanguageSettings,
)
from vacancy_aggregator.config.store import current_language_settings
from vacancy_aggregator.db.models import Exclusion, Vacancy, VacancyGroup
from vacancy_aggregator.domain import groups, hide_watch, position_sync, publications, revisions
from vacancy_aggregator.domain.autolink import auto_link
from vacancy_aggregator.domain.remote_country import apply_remote_country
from vacancy_aggregator.domain.same_page import link_same_page
from vacancy_aggregator.domain.source_metadata import (
    apply_place,
    build_source_metadata,
    canonical_manual_skills,
    keep_filled,
    platform_skill_names,
)
from vacancy_aggregator.extract import extract_metadata
from vacancy_aggregator.language import VERSION as LANGUAGE_VERSION
from vacancy_aggregator.language import allowed as language_allowed
from vacancy_aggregator.places import PlaceRegistry, current_places
from vacancy_aggregator.similarity.search import index_vacancy, store_similar
from vacancy_aggregator.skills import Registry, current_registry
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
    returned: bool = False  # its hidden position returned (spec 029 §4.3)
    auto_hidden: bool = False  # hidden for its language (spec 030 §7)
    first_seen_at: datetime | None = None  # the vacancy's snapshot field (spec 039 §4)


async def _hide_for_language(session: AsyncSession, vacancy: Vacancy) -> None:
    """Hide the new vacancy's position with the reason «Язык вакансии» (spec 030 §7)."""
    group = await groups.position(session, vacancy)
    groups.set_hidden(group, True)
    group.hide_reasons = ["language"]
    group.hidden_auto = True
    await session.flush()
    await groups.ensure_snapshot(session, group, fresh=True)


def _content_values(item: NormalizedVacancy, metadata: dict, origin: Any) -> dict[str, Any]:
    return {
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


async def _create_vacancy(
    session: AsyncSession,
    source_id: str,
    item: NormalizedVacancy,
    metadata: dict[str, Any],
    origin: dict[str, Any],
    version: str,
    now: datetime,
    dedup: DedupSettings | None,
    language: VacancyLanguageSettings | None,
    creation_method: Literal["manual", "by_link", "collected"],
) -> UpsertResult:
    vacancy = Vacancy(
        creation_method=creation_method,
        source_id=source_id,
        external_id=item.external_id,
        raw=item.raw,
        # Spec 048 §3.1: a new vacancy's range is the date the platform gave, if any.
        first_published_at=item.published_at,
        last_published_at=item.published_at,
        first_seen_at=now,
        last_seen_at=now,
        updated_at=now,
        skills_version=version,
        checked_at=now,
        partially_fetched=item.partially_fetched,
        error=item.error,
        **_content_values(item, metadata, origin),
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

    auto_hidden = (
        language is not None
        and language.mode == "hide"
        and not (linked or same_page)
        and not language_allowed(metadata.get("language"), language.allowed)
    )
    if auto_hidden:
        await _hide_for_language(session, vacancy)
    await position_sync.apply(session)

    return UpsertResult("created", vacancy.id, linked, auto_hidden=auto_hidden, first_seen_at=now)


async def _archive_vacancy(session, existing, revision, now) -> UpsertResult:
    """The platform's archive page: close the vacancy, keep the data we have (spec 036 §5.1)."""
    existing.last_seen_at = now
    existing.checked_at = now
    existing.misses = 0

    if existing.is_archived:
        return UpsertResult("unchanged", existing.id, first_seen_at=existing.first_seen_at)

    run_id = revision.run_id if revision is not None else None
    await revisions.record_closed(session, existing, run_id, now)
    existing.is_archived = True
    existing.updated_at = now
    position_sync.touch(session, existing)
    await position_sync.apply(session)
    return UpsertResult("updated", existing.id, first_seen_at=existing.first_seen_at)


async def _update_vacancy(
    session: AsyncSession,
    existing: Vacancy,
    item: NormalizedVacancy,
    metadata: dict[str, Any],
    origin: dict[str, Any],
    version: str,
    filled: dict[str, Any],
    now: datetime,
    dedup: DedupSettings | None,
    revision: revisions.RevisionOrigin | None,
    hiding: HidingSettings | None,
) -> UpsertResult:
    new_values = _content_values(item, metadata, origin)

    # Деталка в этом прогоне не открылась (item.partially_fetched=True), но
    # раньше уже открывалась (existing.partially_fetched=False) — полные данные
    # не перезаписываем данными из ленты. partially_fetched монотонный:
    # false никогда не вернётся в true.
    skip_content = item.partially_fetched and not existing.partially_fetched

    if skip_content:
        changed = False
        text_changed = False
    else:
        # Spec 048 §3.1: a republication widens the range, an empty date keeps it.
        publications.remember(existing, item.published_at)
        changed = any(getattr(existing, f) != new_values[f] for f in _CONTENT_FIELDS)
        text_changed = (existing.title, existing.description_text) != (
            item.title,
            item.description_text,
        )

    recorded = (
        await revisions.record(session, existing, item, revision, now)
        if revision is not None and not skip_content
        else None
    )
    if item.inputs is not None and not skip_content:
        await revisions.save_inputs(session, existing.id, item.inputs)

    # Наблюдение в этом прогоне — всегда, даже если контент не перезаписываем.
    existing.last_seen_at = now
    existing.checked_at = now

    # error — информационное поле: отражаем результат последней попытки.
    existing.error = item.error

    # Collection applies the shared miss/close policy after saving the card (056 §5).
    if not item.partially_fetched:
        existing.misses = 0
        existing.partially_fetched = False  # монотонный: true → false, обратно никогда

    if not skip_content:
        existing.raw = item.raw
        existing.skills_version = version
        if existing.filled_previous != filled:
            # Auxiliary data: it does not make the vacancy «updated» (spec 047 §6.3).
            existing.filled_previous = filled

    if changed:
        for key, value in new_values.items():
            setattr(existing, key, value)
        existing.updated_at = now
        position_sync.touch(session, existing)
    await position_sync.apply(session)

    returned = (
        recorded is not None
        and hiding is not None
        and await hide_watch.check(session, existing, recorded, item, hiding, now)
    )

    if text_changed:
        await index_vacancy(session, existing.id)
        if dedup is not None:
            await store_similar(session, existing.id, dedup)

    return UpsertResult(
        "updated" if changed else "unchanged",
        existing.id,
        returned=returned,
        first_seen_at=existing.first_seen_at,
    )


async def upsert_vacancy(
    session: AsyncSession,
    source_id: str,
    item: NormalizedVacancy,
    extracted: dict[str, Any] | None = None,
    dedup: DedupSettings | None = None,
    revision: revisions.RevisionOrigin | None = None,
    hiding: HidingSettings | None = None,
    language: VacancyLanguageSettings | None = None,
    *,
    creation_method: Literal["manual", "by_link", "collected"] = "collected",
) -> UpsertResult:
    """Insert or update by (source_id, external_id). `manual_metadata` is never written here.

    With `dedup`, a new or changed text gets its similar pairs stored, and a new vacancy may be
    auto-linked (spec 004 §2, §3.2). With `revision`, what the platform changed is kept as a
    revision (spec 028); the item's input data are stored either way. With `language` in mode
    `hide`, a new vacancy alone in its position and not in an allowed language is hidden
    (spec 030 §7): only collection passes it, adding by a link and by hand do not.
    """
    now = datetime.now(UTC)
    registry, places = current_registry(), current_places()
    version = extraction_version(registry, current_specializations(), places)
    metadata, origin = build_source_metadata(item.metadata, extracted or {}, registry)
    apply_remote_country(metadata, origin, item.raw, places)

    existing = await session.scalar(
        select(Vacancy)
        .where(Vacancy.source_id == source_id, Vacancy.external_id == item.external_id)
        .with_for_update()
    )

    filled = dict(existing.filled_previous or {}) if existing else {}
    if existing is not None:
        metadata, origin, filled = keep_filled(
            existing.source_metadata, existing.metadata_origin, filled, metadata, origin
        )
    apply_place(metadata, origin, existing.manual_metadata if existing else None, places)

    if existing is None:
        return await _create_vacancy(
            session,
            source_id,
            item,
            metadata,
            origin,
            version,
            now,
            dedup,
            language,
            creation_method,
        )
    if item.is_archived:
        return await _archive_vacancy(session, existing, revision, now)
    return await _update_vacancy(
        session, existing, item, metadata, origin, version, filled, now, dedup, revision, hiding
    )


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


async def is_stored(session: AsyncSession, source_id: str, external_id: str) -> bool:
    stmt = select(
        exists().where(Vacancy.source_id == source_id, Vacancy.external_id == external_id)
    )
    return bool(await session.scalar(stmt))


async def is_known(session: AsyncSession, source_id: str, external_id: str) -> bool:
    """Already stored or excluded — lets connectors stop paging early.

    An active vacancy without a description counts as unknown: the connector opens it again and
    the upsert completes it (e.g. pages where the description failed to load).
    """
    stmt = select(
        or_(
            exists().where(
                Vacancy.source_id == source_id,
                Vacancy.external_id == external_id,
                or_(
                    Vacancy.is_archived.is_(True),
                    and_(
                        Vacancy.description_text.is_not(None), Vacancy.partially_fetched.is_(False)
                    ),
                ),
            ),
            exists().where(Exclusion.source_id == source_id, Exclusion.external_id == external_id),
        )
    )
    return bool(await session.scalar(stmt))


# Manual skills became canonical on re-extraction (spec 007 §3.3, 011 §6.8): bumps the version
# once, so the edits made before are brought to the registry's names too.
_MANUAL_SKILLS = ":manual-skills"
# `remote_country` is derived from the stored platform data (spec 043 §3.3): one bump re-extracts
# every vacancy and fills the new field without fetching its page again.
_REMOTE_COUNTRY = ":remote-country"


def extraction_version(
    registry: Registry,
    specializations: SpecializationRegistry,
    places: PlaceRegistry | None = None,
) -> str:
    """Of the dictionaries the metadata is extracted with: skills (spec 007 §3.3),
    specializations (spec 013 §3) and places (spec 022 §3.3); in `vacancies.skills_version`.
    The language detection's settings too (spec 030 §4.1): a new share re-extracts the stored."""
    places = places if places is not None else current_places()
    language = current_language_settings()
    detection = "-" if language.mode == "off" else str(language.min_share)
    data = (
        f"{registry.version}:{specializations.version}:{places.version}{_MANUAL_SKILLS}"
        f"{_REMOTE_COUNTRY}:{LANGUAGE_VERSION}:{detection}"
    )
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
    apply_remote_country(metadata, origin, vacancy.raw, places)
    metadata, origin, filled = keep_filled(
        vacancy.source_metadata,
        vacancy.metadata_origin,
        vacancy.filled_previous,
        metadata,
        origin,
    )
    apply_place(metadata, origin, vacancy.manual_metadata, places)
    vacancy.skills_version = extraction_version(registry, specializations, places)
    filled_changed = vacancy.filled_previous != filled
    if filled_changed:
        vacancy.filled_previous = filled
    changed = _canonical_manual(vacancy, registry)
    if metadata != vacancy.source_metadata or origin != vacancy.metadata_origin:
        vacancy.source_metadata, vacancy.metadata_origin = metadata, origin
        return True
    return changed or filled_changed


def _canonical_manual(vacancy: Vacancy, registry: Registry) -> bool:
    """Manual skills by the registry's names (spec 007 §3.2); True if they changed."""
    manual = vacancy.manual_metadata or {}
    if "skills" not in manual:
        return False
    skills = canonical_manual_skills(manual["skills"], registry)
    if skills == manual["skills"]:
        return False
    vacancy.manual_metadata = {**manual, "skills": skills}
    return True


async def canonical_position_skills(
    session: AsyncSession, group_ids: Iterable[int | None], registry: Registry
) -> None:
    """The skills set on these positions (spec 006 §3.3) by the registry's names (007 §3.2)."""
    ids = {g for g in group_ids if g is not None}
    if not ids:
        return
    groups = await session.scalars(
        select(VacancyGroup).where(
            VacancyGroup.id.in_(ids), VacancyGroup.resolutions.has_key("skills")
        )
    )
    for group in groups:
        resolution = group.resolutions["skills"]
        if "value" not in resolution:
            continue
        skills = canonical_manual_skills(resolution["value"], registry)
        if skills != resolution["value"]:
            group.resolutions = {**group.resolutions, "skills": {**resolution, "value": skills}}
            position_sync.touch_groups(session, group.id)


async def reextract(session: AsyncSession, source_id: str | None = None) -> int:
    """`va extract`: re-extract stored vacancies with the current registry."""
    registry, specializations = current_registry(), current_specializations()
    places = current_places()
    stmt = select(Vacancy)
    if source_id is not None:
        stmt = stmt.where(Vacancy.source_id == source_id)
    rows = await session.scalars(stmt)
    vacancies = list(rows)
    changed = [v for v in vacancies if reextract_one(v, registry, specializations, places)]
    position_sync.touch(session, *changed)
    await canonical_position_skills(session, (v.group_id for v in vacancies), registry)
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
                    groups = (v.group_id for v in batch)
                    await canonical_position_skills(session, groups, current)
                    await position_sync.apply(session)
                    changed += len(done)
                    processed += len(batch)
        finally:
            await conn.scalar(select(func.pg_advisory_unlock(lock_key)))

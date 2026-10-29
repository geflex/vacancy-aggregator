"""Storing collected vacancies by the merge rules of spec §5.3."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import exists, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.config.models import DedupSettings
from vacancy_aggregator.connectors.base import NormalizedVacancy
from vacancy_aggregator.db.models import Exclusion, Vacancy
from vacancy_aggregator.domain.autolink import auto_link
from vacancy_aggregator.extract import extract_metadata
from vacancy_aggregator.similarity.search import index_vacancy, store_similar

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
)


@dataclass(frozen=True)
class UpsertResult:
    status: UpsertStatus
    vacancy_id: int
    auto_linked: bool = False  # spec 004 §3.2


def _is_empty(value: Any) -> bool:
    return value is None or value == "" or value == []


def build_source_metadata(
    platform: dict[str, Any], extracted: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, str]]:
    """Platform data wins; extracted values only fill empty fields (spec §3.5)."""
    metadata = {k: v for k, v in platform.items() if not _is_empty(v)}
    origin = dict.fromkeys(metadata, "platform")
    for key, value in extracted.items():
        if key not in metadata and not _is_empty(value):
            metadata[key] = value
            origin[key] = "extracted"
    return metadata, origin


async def upsert_vacancy(
    session: AsyncSession,
    source_id: str,
    item: NormalizedVacancy,
    extracted: dict[str, Any] | None = None,
    dedup: DedupSettings | None = None,
) -> UpsertResult:
    """Insert or update by (source_id, external_id). `manual_metadata` is never written here.

    With `dedup`, a new or changed text gets its similar pairs stored, and a new vacancy may be
    auto-linked (spec 004 §2, §3.2).
    """
    metadata, origin = build_source_metadata(item.metadata, extracted or {})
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
    }

    existing = await session.scalar(
        select(Vacancy)
        .where(Vacancy.source_id == source_id, Vacancy.external_id == item.external_id)
        .with_for_update()
    )
    if existing is None:
        vacancy = Vacancy(
            source_id=source_id,
            external_id=item.external_id,
            raw=item.raw,
            first_seen_at=now,
            last_seen_at=now,
            updated_at=now,
            **new_values,
        )
        session.add(vacancy)
        await session.flush()
        await index_vacancy(session, vacancy.id)
        linked = False
        if dedup is not None:
            await store_similar(session, vacancy.id, dedup)
            linked = await auto_link(session, vacancy.id, dedup)
        return UpsertResult("created", vacancy.id, linked)

    changed = any(getattr(existing, f) != new_values[f] for f in _CONTENT_FIELDS)
    text_changed = (existing.title, existing.description_text) != (
        item.title,
        item.description_text,
    )
    existing.last_seen_at = now
    existing.raw = item.raw
    if changed:
        for key, value in new_values.items():
            setattr(existing, key, value)
        existing.updated_at = now
    await session.flush()
    if text_changed:
        await index_vacancy(session, existing.id)
        if dedup is not None:
            await store_similar(session, existing.id, dedup)
    return UpsertResult("updated" if changed else "unchanged", existing.id)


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


async def reextract(session: AsyncSession, source_id: str | None = None) -> int:
    """Re-run the extractor over stored vacancies, keeping platform-provided fields as is."""
    stmt = select(Vacancy)
    if source_id is not None:
        stmt = stmt.where(Vacancy.source_id == source_id)
    changed = 0
    for vacancy in await session.scalars(stmt):
        platform = {
            k: v
            for k, v in vacancy.source_metadata.items()
            if vacancy.metadata_origin.get(k, "platform") == "platform"
        }
        own = [u for u in [platform.get("tg.channel")] if u]
        text = f"{vacancy.title}\n{vacancy.description_text or ''}"
        metadata, origin = build_source_metadata(
            platform, extract_metadata(text, ignore_usernames=own)
        )
        if metadata != vacancy.source_metadata or origin != vacancy.metadata_origin:
            vacancy.source_metadata, vacancy.metadata_origin = metadata, origin
            changed += 1
    await session.flush()
    return changed

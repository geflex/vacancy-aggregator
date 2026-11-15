"""Uploaded resume files (spec 016 §4)."""

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.db.models import CvFile
from vacancy_aggregator.domain.applications import ResumeStore, StoredFile
from vacancy_aggregator.domain.cv import CvError

from .common import LEVELS, sha256_of
from .snapshots import rename, unreferenced

# --- files (spec 016 §4) -------------------------------------------------------------------------


async def get_file(session: AsyncSession, file_id: int) -> CvFile:
    item = await session.get(CvFile, file_id)
    if item is None:
        raise CvError(404, "файл резюме не найден")
    return item


async def add_file(
    session: AsyncSession,
    resumes: ResumeStore,
    name: str,
    content_type: str,
    chunks: AsyncIterator[bytes],
    *,
    origin: str,
    title: str | None = None,
    lang: str | None = None,
    level: str | None = None,
    direction: str | None = None,
) -> tuple[CvFile, list[str]]:
    """Upload a file; one with the same content already in the library is reused (§4.2).
    Returns the item and the paths written for it."""
    _check_props(lang, level)
    stored = await resumes.save(name, content_type, chunks)
    digest = sha256_of(resumes.path(stored.path).read_bytes())
    existing = await session.scalar(
        select(CvFile).where(CvFile.sha256 == digest).order_by(CvFile.id).limit(1)
    )
    if existing is not None:
        resumes.delete(stored.path)
        return existing, []
    item = CvFile(
        name=(title or "").strip() or Path(stored.name).stem,
        filename=stored.name,
        content_type=stored.content_type,
        size=stored.size,
        path=stored.path,
        sha256=digest,
        lang=lang,
        level=level,
        direction=_direction(direction),
        origin=origin,
    )
    session.add(item)
    await session.flush()
    return item, [stored.path]


def _check_props(lang: str | None, level: str | None) -> None:
    if lang is not None and lang not in ("ru", "en"):
        raise CvError(422, "язык: ru или en")
    if level is not None and level not in LEVELS:
        raise CvError(422, f"уровень: {', '.join(LEVELS)}")


def _direction(value: str | None) -> str | None:
    """A specialization's name (spec 031 §6.3); empty — none."""
    return (value or "").strip() or None


_UNSET: Any = object()


async def update_file(
    session: AsyncSession,
    file_id: int,
    *,
    name: str | None = None,
    lang: str | None = _UNSET,
    level: str | None = _UNSET,
    direction: str | None = _UNSET,
    note: str | None = None,
) -> CvFile:
    item = await get_file(session, file_id)
    _check_props(None if lang is _UNSET else lang, None if level is _UNSET else level)
    if name is not None:
        await rename(session, item, name)
    if lang is not _UNSET:
        item.lang = lang
    if level is not _UNSET:
        item.level = level
    if direction is not _UNSET:
        item.direction = _direction(direction)
    if note is not None:
        item.note = note
    item.updated_at = func.now()
    await session.flush()
    await session.refresh(item)
    return item


def file_stored(item: CvFile) -> StoredFile:
    return StoredFile(item.filename, item.content_type, item.size, item.path)


async def delete_file(session: AsyncSession, file_id: int) -> list[str]:
    item = await get_file(session, file_id)
    path = item.path
    await session.delete(item)
    await session.flush()
    return await unreferenced(session, [path])

"""The cover letter draft of a vacancy (spec 046 §4): one row, shared by the dialog and the chat."""

from datetime import UTC, datetime
from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.cv.model import LANGS
from vacancy_aggregator.db.models import CoverLetterDraft

type Source = Literal["manual", "generation", "chat"]

SOURCES: tuple[Source, ...] = ("manual", "generation", "chat")


def _now() -> datetime:
    return datetime.now(UTC)


async def get(session: AsyncSession, vacancy_id: int) -> CoverLetterDraft | None:
    return await session.scalar(
        select(CoverLetterDraft).where(CoverLetterDraft.vacancy_id == vacancy_id)
    )


async def upsert(
    session: AsyncSession,
    vacancy_id: int,
    *,
    text: str,
    lang: str = "ru",
    cv_variant_id: int | None = None,
    source: str = "manual",
    generation_id: int | None = None,
) -> CoverLetterDraft | None:
    """Writes the current text; an empty text removes the draft (spec §3.5)."""
    if lang not in LANGS:
        raise ValueError("язык черновика: ru или en")
    if source not in SOURCES:
        raise ValueError("источник черновика: manual, generation или chat")
    row = await get(session, vacancy_id)
    text = text.strip()
    if not text:
        if row is not None:
            await session.delete(row)
            await session.flush()
        return None
    if row is None:
        row = CoverLetterDraft(
            vacancy_id=vacancy_id,
            text=text,
            lang=lang,
            cv_variant_id=cv_variant_id,
            source=source,
            generation_id=generation_id,
        )
        session.add(row)
        await session.flush()
    else:
        row.text = text
        row.lang = lang
        row.cv_variant_id = cv_variant_id
        row.source = source
        row.generation_id = generation_id
        row.updated_at = _now()
        await session.flush()
    return row


async def delete(session: AsyncSession, vacancy_id: int) -> bool:
    row = await get(session, vacancy_id)
    if row is None:
        return False
    await session.delete(row)
    await session.flush()
    return True

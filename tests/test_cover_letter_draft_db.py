"""The cover letter draft (spec 046 §4): one row per vacancy, empty text deletes."""

import pytest
from sqlalchemy import func, select

from vacancy_aggregator.db.models import CoverLetterDraft, Source, Vacancy, VacancyGroup
from vacancy_aggregator.domain import cover_letter_draft as drafts
from vacancy_aggregator.domain import position_sync

pytestmark = pytest.mark.db


async def _vacancy(session, external_id: str = "1") -> int:
    session.add(Source(id="hh", platform="hh", name="hh.ru"))
    await session.flush()
    group = VacancyGroup()
    session.add(group)
    await session.flush()
    vacancy = Vacancy(
        source_id="hh",
        external_id=external_id,
        title="Python",
        group_id=group.id,
        source_metadata={},
    )
    session.add(vacancy)
    await session.flush()
    position_sync.touch(session, vacancy)
    await position_sync.apply(session)
    return vacancy.id


@pytest.fixture
async def vacancy_id(db) -> int:
    async with db.begin() as session:
        return await _vacancy(session)


async def test_upsert_one_per_vacancy(db, vacancy_id: int) -> None:
    async with db.begin() as session:
        row = await drafts.upsert(
            session, vacancy_id, text="  Привет  ", lang="ru", source="manual"
        )
        assert row is not None and row.text == "Привет"
        first = row.updated_at
        again = await drafts.upsert(
            session, vacancy_id, text="Другой", lang="en", source="generation", generation_id=None
        )
        assert again is not None and again.id == row.id
        assert again.lang == "en" and again.source == "generation"
        assert again.updated_at >= first
        count = await session.scalar(select(func.count()).select_from(CoverLetterDraft))
        assert count == 1


async def test_empty_text_deletes(db, vacancy_id: int) -> None:
    async with db.begin() as session:
        await drafts.upsert(session, vacancy_id, text="Письмо")
        assert await drafts.upsert(session, vacancy_id, text="   ") is None
        assert await drafts.get(session, vacancy_id) is None


async def test_validation(db, vacancy_id: int) -> None:
    async with db.begin() as session:
        with pytest.raises(ValueError, match="язык"):
            await drafts.upsert(session, vacancy_id, text="x", lang="de")
        with pytest.raises(ValueError, match="источник"):
            await drafts.upsert(session, vacancy_id, text="x", source="other")


async def test_vacancy_cascade(db, vacancy_id: int) -> None:
    async with db.begin() as session:
        await drafts.upsert(session, vacancy_id, text="Письмо")
        vacancy = await session.get(Vacancy, vacancy_id)
        assert vacancy is not None
        await session.delete(vacancy)
    async with db.begin() as session:
        assert await session.scalar(select(func.count()).select_from(CoverLetterDraft)) == 0

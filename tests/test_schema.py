"""Generated columns of `vacancies` implement spec §5.2 (effective metadata) and FTS."""

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.db.models import Source, Vacancy
from vacancy_aggregator.domain import position_sync

pytestmark = pytest.mark.db


async def _vacancy(session: AsyncSession, **kwargs) -> Vacancy:
    session.add(Source(id="src", platform="telegram", name="src"))
    vacancy = Vacancy(source_id="src", external_id="1", **kwargs)
    position_sync.new_vacancy(session, vacancy)
    await position_sync.apply(session)
    await session.refresh(vacancy)
    return vacancy


async def test_override_wins_null_clears_missing_falls_back(session: AsyncSession) -> None:
    vacancy = await _vacancy(
        session,
        title="Python developer",
        source_metadata={"company": "Acme", "salary_from": 100, "location": ["Минск"]},
        manual_metadata={"salary_from": 200, "location": None},
    )
    assert vacancy.effective_metadata == {"company": "Acme", "salary_from": 200, "location": None}

    # Reset an override = remove the key: the platform value comes back.
    vacancy.manual_metadata = {"location": None}
    position_sync.touch(session, vacancy)
    await position_sync.apply(session)
    await session.refresh(vacancy)
    assert vacancy.effective_metadata["salary_from"] == 100


async def test_title_and_description_overrides(session: AsyncSession) -> None:
    vacancy = await _vacancy(
        session,
        title="Platform title",
        description_text="platform text",
        manual_metadata={"title": "My title"},
    )
    assert vacancy.effective_title == "My title"
    assert vacancy.effective_description == "platform text"


@pytest.mark.parametrize(
    ("query", "matches"),
    [
        ("разработчика", True),  # word form of "разработчик"
        ("разработчики", True),
        ("developers", True),  # english stemming
        ("acme", False),  # the company is not searched (B73)
        ("senior", True),
        ("тестировщик", False),
    ],
)
async def test_search_vector(session: AsyncSession, query: str, matches: bool) -> None:
    vacancy = await _vacancy(
        session,
        title="Senior developer",
        description_text="Ищем опытного разработчика Python",
        source_metadata={"company": "Acme"},
    )
    result = await session.scalar(
        select(Vacancy.id).where(
            Vacancy.id == vacancy.id,
            Vacancy.search_vector.op("@@")(
                text("(to_tsquery('russian', :q) || to_tsquery('english', :q))").bindparams(q=query)
            ),
        )
    )
    assert (result is not None) is matches


async def test_trigram_similarity_available(session: AsyncSession) -> None:
    assert (
        await session.scalar(text("SELECT similarity('python developer', 'python developers')"))
        > 0.5
    )

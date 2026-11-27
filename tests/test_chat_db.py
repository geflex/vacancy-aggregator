"""Chats, messages and branches in the database (spec 045 §8)."""

import pytest
from sqlalchemy import delete, func, select

from vacancy_aggregator.chat import threads
from vacancy_aggregator.db.models import ChatMessage, ChatThread, Source, Vacancy, VacancyGroup
from vacancy_aggregator.domain import position_sync

pytestmark = pytest.mark.db


async def _vacancy(session) -> int:
    source = Source(id="hh", platform="hh", name="hh.ru")
    session.add(source)
    await session.flush()
    group = VacancyGroup()
    session.add(group)
    await session.flush()
    vacancy = Vacancy(
        source_id="hh",
        external_id="1",
        title="Python-разработчик",
        description_text="FastAPI",
        group_id=group.id,
        source_metadata={"company": "Acme"},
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


async def test_thread_and_active_branch(db, vacancy_id: int) -> None:
    async with db.begin() as session:
        thread = await threads.create(session, vacancy_id)
        assert thread.title == "Новый чат"
        user = await threads.append(
            session, thread, parent_id=None, role="user", kind="text", content="Что улучшить?"
        )
        answer = await threads.append(
            session,
            thread,
            parent_id=user.id,
            role="assistant",
            kind="text",
            content="Начните с опыта.",
        )
        assert thread.title == "Что улучшить?"
        assert thread.current_leaf_id == answer.id
        assert [m.id for m in await threads.path(session, thread)] == [user.id, answer.id]
        rows = await threads.list_(session, vacancy_id)
        assert len(rows) == 1
        assert rows[0].message_count == 2

        # A repeat: a sibling under the same user message becomes the active leaf.
        other = await threads.append(
            session,
            thread,
            parent_id=user.id,
            role="assistant",
            kind="text",
            content="Другой ответ.",
        )
        assert [m.id for m in await threads.path(session, thread)] == [user.id, other.id]
        assert await threads.siblings(session, other) == [answer.id, other.id]

        # Switching to the first version: its version's leaf becomes active.
        await threads.activate(session, thread, answer.id)
        assert [m.id for m in await threads.path(session, thread)] == [user.id, answer.id]


async def test_branch_of_an_edited_message(db, vacancy_id: int) -> None:
    async with db.begin() as session:
        thread = await threads.create(session, vacancy_id)
        user = await threads.append(
            session, thread, parent_id=None, role="user", kind="text", content="Первый"
        )
        first = await threads.append(
            session, thread, parent_id=user.id, role="assistant", kind="text", content="Ответ 1"
        )
        edited = await threads.append(
            session, thread, parent_id=None, role="user", kind="text", content="Второй"
        )
        second = await threads.append(
            session, thread, parent_id=edited.id, role="assistant", kind="text", content="Ответ 2"
        )
        # Two roots are versions of the first message.
        assert await threads.siblings(session, edited) == [user.id, edited.id]
        assert [m.id for m in await threads.path(session, thread)] == [edited.id, second.id]
        await threads.activate(session, thread, user.id)
        # The latest leaf of the first version's subtree is its answer.
        assert [m.id for m in await threads.path(session, thread)] == [user.id, first.id]


async def test_clear_twice_and_help_note(db, vacancy_id: int) -> None:
    async with db.begin() as session:
        thread = await threads.create(session, vacancy_id)
        user = await threads.append(
            session, thread, parent_id=None, role="user", kind="text", content="Вопрос"
        )
        first = await threads.clear(session, thread)
        second = await threads.clear(session, thread)
        assert first.id == second.id
        help_note = await threads.note(session, thread, "Команды", kind="help")
        assert help_note.parent_id == first.id
        assert [m.id for m in await threads.path(session, thread)] == [
            user.id,
            first.id,
            help_note.id,
        ]


async def test_delete_and_stale(db, vacancy_id: int) -> None:
    async with db.begin() as session:
        thread = await threads.create(session, vacancy_id)
        await threads.append(
            session,
            thread,
            parent_id=None,
            role="assistant",
            kind="text",
            status="running",
        )
        assert await threads.stop_stale(session) == 1
    async with db.begin() as session:
        assert await session.scalar(select(func.count()).select_from(ChatMessage)) == 1
        await threads.delete_(session, thread.id)
    async with db.begin() as session:
        assert await session.scalar(select(func.count()).select_from(ChatThread)) == 0
        assert await session.scalar(select(func.count()).select_from(ChatMessage)) == 0


async def test_patch_and_broken_leaf(db, vacancy_id: int) -> None:
    async with db.begin() as session:
        thread = await threads.create(session, vacancy_id)
        await threads.patch(session, thread, fields={"title": "Новое имя", "preset_id": "a"})
        assert thread.title == "Новое имя"
        assert thread.preset_id == "a"
        # A leaf that is gone falls back to the newest message.
        await threads.append(
            session, thread, parent_id=None, role="user", kind="text", content="Раз"
        )
        thread.current_leaf_id = 999_999
        await session.flush()
        assert len(await threads.path(session, thread)) == 1


async def test_general_thread_is_outside_vacancy_lists(db, vacancy_id: int) -> None:
    """A chat without a vacancy lives in its own list and keeps an optional context one (051 §4)."""
    async with db.begin() as session:
        own = await threads.create(session, vacancy_id)
        general = await threads.create(session, None, context_vacancy_id=vacancy_id)
        general_id = general.id
        assert general.vacancy_id is None and general.context_vacancy_id == vacancy_id
    async with db.begin() as session:
        assert [row.thread.id for row in await threads.list_(session, vacancy_id)] == [own.id]
        assert [row.thread.id for row in await threads.list_(session, None)] == [general_id]

    # Deleting the context vacancy leaves the chat without it.
    async with db.begin() as session:
        await session.execute(delete(Vacancy).where(Vacancy.id == vacancy_id))
    async with db.begin() as session:
        row = await threads.get(session, general_id)
        assert row.context_vacancy_id is None

"""The feed review against the database: snapshot, marks and applying an action."""

import pytest

from vacancy_aggregator.chat.config import FeedReviewSettings
from vacancy_aggregator.db.models import (
    FeedReviewItem,
    FeedReviewRun,
    Source,
    Vacancy,
    VacancyGroup,
)
from vacancy_aggregator.domain.feed import FeedFilters
from vacancy_aggregator.feed_review import actions, marks, snapshot, store
from vacancy_aggregator.places import get_place_store
from vacancy_aggregator.skills import get_skill_store
from vacancy_aggregator.specializations import get_specialization_store

pytestmark = pytest.mark.db


async def _seed(db):
    async with db.begin() as session:
        session.add(Source(id="hh", platform="hh", name="hh.ru"))
        group = VacancyGroup(merged={"company": "Acme"}, resolutions={})
        session.add(group)
        await session.flush()
        vacancy = Vacancy(
            source_id="hh",
            external_id="1",
            title="Python developer",
            description_text="Python backend",
            url="https://hh.ru/vacancy/1",
            group_id=group.id,
            source_metadata={"company": "Acme", "skills": [{"name": "Python"}]},
            metadata_origin={"company": "platform"},
        )
        session.add(vacancy)
        await session.flush()
        from vacancy_aggregator.domain import position_sync

        position_sync.touch(session, vacancy)
        await position_sync.apply(session)
        return group.id, vacancy.id


async def test_snapshot_and_fingerprint(db) -> None:
    group_id, _ = await _seed(db)
    settings = FeedReviewSettings(max_items=10)
    async with db.begin() as session:
        made = await snapshot.create(session, FeedFilters(has_application=False), settings)
        assert [item.position_id for item in made.items] == [group_id]
        assert made.items[0].data["metadata_origins"]["company"] == "platform"
        fingerprint = await marks.members_fingerprint(session, group_id)
        await marks.mark(session, group_id, None)
    async with db.begin() as session:
        assert await marks.reviewed(session, group_id)
        made = await snapshot.create(
            session, FeedFilters(has_application=False), FeedReviewSettings()
        )
        assert made.items == [] and made.skipped_reviewed == 1
        assert fingerprint


async def test_hide_action_applies_and_marks_the_position(db) -> None:
    group_id, vacancy_id = await _seed(db)
    async with db.begin() as session:
        run = FeedReviewRun(thread_id=None, command_id="feed-review", status="running")  # type: ignore[arg-type]
        # a thread is required by the schema; make one through the chat domain
        from vacancy_aggregator.chat import threads

        thread = await threads.create(session, None)
        run.thread_id = thread.id
        session.add(run)
        await session.flush()
        item = FeedReviewItem(
            run_id=run.id,
            position_id=group_id,
            target_vacancy_id=vacancy_id,
            snapshot={},
        )
        session.add(item)
        await session.flush()
        deps = actions.Deps(
            registry=get_skill_store().load(),
            specializations=get_specialization_store().load(),
            places=get_place_store().load(),
        )
        action = await actions.propose(session, item, "hide", {"hide_reasons": ["stack"]})
        note = await actions.propose(session, item, "note", {"note": "не тот стек"})
        result = await actions.apply_one(session, action, deps)
        assert result.status == "applied"
        assert (await actions.apply_one(session, note, deps)).status == "applied"
        from vacancy_aggregator.domain import groups

        vacancy = await session.get(Vacancy, vacancy_id)
        group = await groups.position(session, vacancy)
        assert group.hidden and group.hide_reasons == ["stack"]
        assert "не тот стек" in group.notes
        assert await marks.reviewed(session, group_id)
        # idempotent
        assert (await actions.apply_one(session, action, deps)).status == "applied"


async def test_item_update_keeps_updated_at_loaded(db) -> None:
    """Правка пункта не оставляет updated_at протухшим (issue #222)."""
    group_id, vacancy_id = await _seed(db)
    async with db.begin() as session:
        from vacancy_aggregator.chat import threads

        thread = await threads.create(session, None)
        run = FeedReviewRun(thread_id=thread.id, command_id="feed-review", status="running")
        session.add(run)
        await session.flush()
        item = FeedReviewItem(
            run_id=run.id,
            position_id=group_id,
            target_vacancy_id=vacancy_id,
            snapshot={},
        )
        session.add(item)
        await session.flush()
        item.state = "decided"
        await store.flush(session)
        # чтение после flush не должно требовать нового запроса в БД
        assert item.updated_at is not None

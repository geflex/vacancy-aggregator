"""The decisions queue (spec 054): outcomes, decisions, filters and the snapshot prefilter."""

import pytest

from vacancy_aggregator.chat import threads
from vacancy_aggregator.chat.config import FeedReviewSettings
from vacancy_aggregator.db.models import (
    FeedReviewAction,
    FeedReviewItem,
    FeedReviewRun,
    Source,
    Vacancy,
    VacancyGroup,
)
from vacancy_aggregator.domain.feed import FeedFilters
from vacancy_aggregator.feed_review import queue, snapshot

pytestmark = pytest.mark.db


def _action(
    action_id: int, kind: str, status: str = "pending", payload: dict | None = None
) -> FeedReviewAction:
    return FeedReviewAction(id=action_id, kind=kind, status=status, payload=payload or {})


def test_outcomes_and_decisions_are_pure() -> None:
    assert queue.outcome("error", []) == "error"
    assert queue.outcome("skipped", []) == "skipped"
    assert queue.outcome("waiting", []) == "pause"
    assert queue.outcome("decided", [_action(1, "note")]) == "awaiting"
    assert queue.outcome("decided", [_action(1, "note", "applied")]) == "applied"
    assert queue.outcome("decided", [_action(1, "note", "rejected")]) == "rejected"
    assert queue.outcome("decided", []) == "awaiting"

    assert queue.decision_kind("decided", []) == "none"
    assert queue.decision_kind("decided", [_action(1, "delete")]) == "delete"
    assert queue.decision_kind("decided", [_action(1, "note"), _action(2, "hide")]) == "hide"
    assert (
        queue.decision_kind("decided", [_action(1, "priority", payload={"priority": 5})]) == "high"
    )
    assert (
        queue.decision_kind("decided", [_action(1, "priority", payload={"priority": 3})])
        == "medium"
    )
    assert (
        queue.decision_kind("decided", [_action(1, "priority", payload={"priority": 1})]) == "low"
    )
    # Pending actions win over older rejected ones of another kind.
    assert (
        queue.decision_kind(
            "decided",
            [
                _action(1, "hide", "rejected"),
                _action(2, "priority", payload={"priority": 5}),
            ],
        )
        == "high"
    )


async def _seed(db):
    async with db.begin() as session:
        session.add(Source(id="hh", platform="hh", name="hh.ru"))
        groups = []
        vacancies = []
        for i in range(4):
            group = VacancyGroup(merged={"company": f"Acme {i}"})
            session.add(group)
            await session.flush()
            vacancy = Vacancy(
                source_id="hh",
                external_id=str(i),
                title=f"Python {i}",
                description_text="Python backend",
                url=f"https://hh.ru/vacancy/{i}",
                group_id=group.id,
                source_metadata={"company": f"Acme {i}"},
                metadata_origin={"company": "platform"},
            )
            session.add(vacancy)
            await session.flush()
            groups.append(group)
            vacancies.append(vacancy)
        from vacancy_aggregator.domain import position_sync

        for vacancy in vacancies:
            position_sync.touch(session, vacancy)
        await position_sync.apply(session)
        thread = await threads.create(session, None)
        run = FeedReviewRun(thread_id=thread.id, command_id="feed-review", status="done")
        session.add(run)
        await session.flush()
        data = [
            ("hide", "decided", [("hide", "pending"), ("note", "pending")]),
            ("high", "decided", [("priority", "applied", {"priority": 5})]),
            ("medium", "waiting", [("priority", "pending", {"priority": 3})]),
            ("error", "error", []),
        ]
        for i, (group, (_, state, actions)) in enumerate(zip(groups, data, strict=True)):
            item = FeedReviewItem(
                run_id=run.id,
                position_id=group.id,
                target_vacancy_id=vacancies[i].id,
                snapshot={"position_id": group.id, "title": f"Python {i}"},
                state=state,
            )
            session.add(item)
            await session.flush()
            for kind, status, *payload in actions:
                session.add(
                    FeedReviewAction(
                        run_id=run.id,
                        item_id=item.id,
                        kind=kind,
                        status=status,
                        payload=payload[0] if payload else {},
                    )
                )
        await session.flush()
        return groups, vacancies, run.id


async def test_queue_filters_facets_and_order(db) -> None:
    await _seed(db)
    async with db.begin() as session:
        page = await queue.queue(session, status="awaiting", prio=True, order="desc")
        assert [row.outcome for row in page.items] == ["pause", "awaiting"]
        assert [row.decision_kind for row in page.items] == ["medium", "hide"]
        assert page.facets.status["awaiting"] == 2
        assert page.facets.status["applied"] == 1
        assert page.facets.status["all"] == 4
        assert page.facets.decisions["hide"] == 1
        assert page.facets.decisions["medium"] == 1
        assert page.facets.decisions["high"] == 0
        assert page.facets.summary.awaiting == 2
        assert page.facets.pending["hide"] == 1
        assert page.facets.pending["note"] == 1
        assert page.facets.pending["priority"] == 1

        reversed_page = await queue.queue(session, status="awaiting", prio=True, order="asc")
        assert [row.decision_kind for row in reversed_page.items] == ["hide", "medium"]

        hidden = await queue.queue(session, status="awaiting", decision="hide")
        assert len(hidden.items) == 1 and hidden.items[0].decision_kind == "hide"

        applied = await queue.queue(session, status="applied")
        assert len(applied.items) == 1 and applied.items[0].decision_kind == "high"

        errors = await queue.queue(session, status="all", decision="none")
        assert [row.outcome for row in errors.items] == ["error"]


async def test_queue_run_filter_and_prefilter(db) -> None:
    groups, vacancies, run_id = await _seed(db)
    async with db.begin() as session:
        page = await queue.queue(session, status="all", run_id=run_id)
        assert len(page.items) == 4
        assert page.facets.runs[0].count == 4
        thread = await threads.create(session, None)
        other = FeedReviewRun(thread_id=thread.id, command_id="feed-review", status="done")
        session.add(other)
        await session.flush()
        session.add(
            FeedReviewItem(
                run_id=other.id,
                position_id=groups[3].id,
                target_vacancy_id=vacancies[3].id,
                snapshot={},
                state="waiting",
            )
        )
        await session.flush()
        made = await snapshot.create(
            session, FeedFilters(has_application=False), FeedReviewSettings()
        )
        # Pending actions and pauses keep their positions out of a new snapshot; the applied one
        # is taken again.
        positions = {item.position_id for item in made.items}
        assert groups[0].id not in positions
        assert groups[1].id in positions
        assert groups[2].id not in positions
        assert groups[3].id not in positions
        assert made.skipped_pending == 3


async def test_queue_shows_one_card_per_position(db) -> None:
    groups, vacancies, _ = await _seed(db)
    async with db.begin() as session:
        thread = await threads.create(session, None)
        run = FeedReviewRun(thread_id=thread.id, command_id="feed-review", status="done")
        session.add(run)
        await session.flush()
        item = FeedReviewItem(
            run_id=run.id,
            position_id=groups[0].id,
            target_vacancy_id=vacancies[0].id,
            snapshot={"title": "Python 0"},
            state="decided",
        )
        session.add(item)
        await session.flush()
        session.add(
            FeedReviewAction(
                run_id=run.id,
                item_id=item.id,
                kind="note",
                status="applied",
                payload={"note": "новый разбор"},
            )
        )
        await session.flush()
    async with db.begin() as session:
        page = await queue.queue(session, status="all")
        assert len(page.items) == 4
        first = next(row for row in page.items if row.item.position_id == groups[0].id)
        assert first.item.run_id == run.id
        assert first.outcome == "applied"

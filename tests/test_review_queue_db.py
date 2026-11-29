"""The decisions queue (spec 054): outcomes, decisions, filters and the snapshot prefilter."""

from datetime import UTC, datetime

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


async def test_queue_sorts_by_position_dates(db) -> None:
    """Sort items are the feed's (spec 054 §3.3): first/last publication and discovery dates."""
    async with db.begin() as session:
        session.add(Source(id="hh", platform="hh", name="hh.ru"))
        # name → (first published, last published, discovered); C has no platform dates.
        dates = {
            "A": (
                datetime(2026, 1, 1, tzinfo=UTC),
                datetime(2026, 1, 5, tzinfo=UTC),
                datetime(2026, 1, 10, tzinfo=UTC),
            ),
            "B": (
                datetime(2026, 1, 2, tzinfo=UTC),
                datetime(2026, 3, 1, tzinfo=UTC),
                datetime(2026, 1, 2, tzinfo=UTC),
            ),
            "C": (None, None, datetime(2025, 11, 1, tzinfo=UTC)),
            "D": (
                datetime(2026, 1, 3, tzinfo=UTC),
                datetime(2026, 2, 1, tzinfo=UTC),
                datetime(2025, 12, 1, tzinfo=UTC),
            ),
        }
        from vacancy_aggregator.domain import position_sync

        thread = await threads.create(session, None)
        run = FeedReviewRun(thread_id=thread.id, command_id="feed-review", status="done")
        session.add(run)
        await session.flush()
        vacancies = []
        for name, (first, last, seen) in dates.items():
            group = VacancyGroup(merged={"company": f"Acme {name}"})
            session.add(group)
            await session.flush()
            vacancy = Vacancy(
                source_id="hh",
                external_id=name,
                title=name,
                url=f"https://hh.ru/vacancy/{name}",
                group_id=group.id,
                source_metadata={"company": f"Acme {name}"},
                metadata_origin={"company": "platform"},
                first_published_at=first,
                last_published_at=last,
                published_at=first,
                first_seen_at=seen,
                last_seen_at=seen,
            )
            session.add(vacancy)
            await session.flush()
            vacancies.append(vacancy)
            session.add(
                FeedReviewItem(
                    run_id=run.id,
                    position_id=group.id,
                    target_vacancy_id=vacancy.id,
                    snapshot={"position_id": group.id, "title": name},
                    state="decided",
                )
            )
            await session.flush()
        for vacancy in vacancies:
            position_sync.touch(session, vacancy)
        await position_sync.apply(session)

        async def names(sort: queue.Sort) -> list[str]:
            page = await queue.queue(session, status="all", sort=sort, prio=False)
            return [row.vacancy.title for row in page.items if row.vacancy is not None]

        assert await names("published") == ["D", "B", "A", "C"]
        assert await names("last_published") == ["B", "D", "A", "C"]
        assert await names("first_seen") == ["A", "B", "D", "C"]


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

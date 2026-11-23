"""Spec 038: new vacancies of a run grouped by saved filter sets."""

from pathlib import Path

import pytest

from vacancy_aggregator.config import parse_config
from vacancy_aggregator.cv.match import Match
from vacancy_aggregator.db.models import Vacancy
from vacancy_aggregator.domain import notification_sets, position_sync, saved_filters
from vacancy_aggregator.domain.sources import sync_sources

pytestmark = pytest.mark.db


def settings(sets: list[tuple[int, int]] | None = None, *, dedupe: bool = True, all_max: int = 10):
    if sets:
        body = "  sets:\n" + "\n".join(
            f"    - {{id: {filter_id}, max_items: {limit}}}" for filter_id, limit in sets
        )
    else:
        body = "  sets: []"
    text = f"""\
keywords: [python]
notifications:
  all_max_items: {all_max}
  dedupe_sets: {str(dedupe).lower()}
{body}
sources:
  - {{id: hh, platform: hh}}
"""
    return parse_config(text, Path("settings.yaml")).settings


def add(session, external_id: str, title: str, metadata: dict) -> Vacancy:
    vacancy = Vacancy(
        source_id="hh",
        external_id=external_id,
        title=title,
        description_text=title,
        source_metadata=metadata,
    )
    position_sync.new_vacancy(session, vacancy)
    return vacancy


async def test_sets_counts_dedup_and_all_last(session) -> None:
    await sync_sources(session, settings())
    backend = await saved_filters.create(session, "Backend", "skills=Backend")
    python = await saved_filters.create(session, "Python", "skills=Python")
    cfg = settings([(backend.id, 10), (python.id, 10), (999, 10)])
    v1 = add(session, "1", "Python backend", {"skills": [{"name": "Python"}, {"name": "Backend"}]})
    v2 = add(session, "2", "Python only", {"skills": [{"name": "Python"}]})
    v3 = add(session, "3", "Java backend", {"skills": [{"name": "Java"}, {"name": "Backend"}]})
    await position_sync.apply(session)
    ids = [v1.id, v2.id, v3.id]

    summaries = await notification_sets.set_summaries(session, cfg, ids)

    assert [s.name for s in summaries] == ["Backend", "Python", "Все"]
    by_name = {s.name: s for s in summaries}
    # Counts are full; the lists carry everything after dedup, the template limits it (039 §5.2).
    assert (by_name["Backend"].count, by_name["Backend"].available) == (2, 2)
    assert {i.vacancy_id for i in by_name["Backend"].items} == {v1.id, v3.id}
    assert (by_name["Python"].count, by_name["Python"].available) == (2, 1)
    assert [i.vacancy_id for i in by_name["Python"].items] == [v2.id]
    assert (by_name["Все"].count, by_name["Все"].available) == (3, 0)
    assert by_name["Все"].items == []
    assert [s.max_items for s in summaries] == [10, 10, 10]


async def test_dedupe_can_be_turned_off(session) -> None:
    await sync_sources(session, settings())
    backend = await saved_filters.create(session, "Backend", "skills=Backend")
    python = await saved_filters.create(session, "Python", "skills=Python")
    cfg = settings([(backend.id, 10), (python.id, 10)], dedupe=False)
    v1 = add(session, "1", "Both", {"skills": [{"name": "Python"}, {"name": "Backend"}]})
    await position_sync.apply(session)

    summaries = await notification_sets.set_summaries(session, cfg, [v1.id])

    assert all(any(i.vacancy_id == v1.id for i in s.items) for s in summaries)


async def test_broken_set_is_skipped(session) -> None:
    await sync_sources(session, settings())
    backend = await saved_filters.create(session, "Backend", "skills=Backend")
    broken = await saved_filters.create(session, "Python", "q=(")
    cfg = settings([(backend.id, 10), (broken.id, 10)])
    v1 = add(session, "1", "Backend", {"skills": [{"name": "Backend"}]})
    await position_sync.apply(session)

    summaries = await notification_sets.set_summaries(session, cfg, [v1.id])

    assert [s.name for s in summaries] == ["Backend", "Все"]


async def test_only_selected_sets_are_used(session) -> None:
    await sync_sources(session, settings())
    backend = await saved_filters.create(session, "Backend", "skills=Backend")
    await saved_filters.create(session, "Python", "skills=Python")
    cfg = settings([(backend.id, 10)])
    v1 = add(session, "1", "Python", {"skills": [{"name": "Python"}]})
    await position_sync.apply(session)

    summaries = await notification_sets.set_summaries(session, cfg, [v1.id])

    assert [s.name for s in summaries] == ["Все"]
    assert all(any(i.vacancy_id == v1.id for i in s.items) for s in summaries)


def test_items_are_ordered_by_match() -> None:
    scores = {
        1: Match(score=50, missing=[], short=[]),
        2: Match(score=80, missing=[], short=[]),
        3: None,
    }
    ordered = notification_sets._ordered([1, 2, 3], scores, {1: 1, 2: 0, 3: 2})

    assert [(i.vacancy_id, i.score) for i in ordered] == [(2, 80), (1, 50), (3, None)]


async def test_empty_new_ids_mean_no_summaries(session) -> None:
    assert await notification_sets.set_summaries(session, settings(), []) == []


async def test_max_items_zero_drops_the_set_and_its_dedup(session) -> None:
    await sync_sources(session, settings())
    backend = await saved_filters.create(session, "Backend", "skills=Backend")
    python = await saved_filters.create(session, "Python", "skills=Python")
    cfg = settings([(backend.id, 0), (python.id, 10)])
    v1 = add(session, "1", "Both", {"skills": [{"name": "Python"}, {"name": "Backend"}]})
    await position_sync.apply(session)

    summaries = await notification_sets.set_summaries(session, cfg, [v1.id])

    # The zero-limit set has no block and does not hide its vacancies from the next ones.
    assert [s.name for s in summaries] == ["Python", "Все"]
    assert [i.vacancy_id for i in summaries[0].items] == [v1.id]


async def test_all_set_can_be_turned_off(session) -> None:
    await sync_sources(session, settings())
    backend = await saved_filters.create(session, "Backend", "skills=Backend")
    cfg = settings([(backend.id, 10)], all_max=0)
    v1 = add(session, "1", "Backend", {"skills": [{"name": "Backend"}]})
    await position_sync.apply(session)

    assert [s.name for s in await notification_sets.set_summaries(session, cfg, [v1.id])] == [
        "Backend"
    ]

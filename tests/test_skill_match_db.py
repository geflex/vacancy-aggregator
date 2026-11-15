"""The skill match score in Postgres (spec 011 §6.2, §6.8; criterion 15)."""

from typing import Any

import pytest

from vacancy_aggregator.domain.skill_match import score_against

pytestmark = pytest.mark.db

MINE = {"python": 6.0, "docker": 4.0}


async def _score(session, skills: Any, mine: dict[str, float | None] = MINE):
    return (await score_against(session, skills, [mine]))[0]


async def test_score(session) -> None:
    # The example of §6.2: (1·1 + 1·0 + 0.5·1) / 2.5.
    skills = [
        {"name": "Python", "min_years": 3},
        {"name": "Kafka"},
        {"name": "Docker", "optional": True},
    ]
    result = await _score(session, skills)
    assert result is not None and result.score == 60
    assert result.missing == ["Kafka"] and result.short == []
    # Optional weighs half: the same skill missing costs less; a missing optional is not listed.
    found = await _score(session, [{"name": "Python"}, {"name": "Kafka", "optional": True}])
    assert found.score == 67 and found.missing == []
    # Less experience than asked: the share, listed as short.
    short = await _score(session, [{"name": "Docker", "min_years": 8}])
    assert short.score == 50
    assert [(s.name, s.years, s.min_years) for s in short.short] == [("Docker", 4.0, 8.0)]
    # Without years (or 0): all, or half when years are asked, and not «short» (spec 018 §3.6).
    for years in (None, 0.0):
        assert (await _score(session, [{"name": "Go"}], {"go": years})).score == 100
        asked = await _score(session, [{"name": "Go", "min_years": 3}], {"go": years})
        assert asked.score == 50 and asked.short == [] and asked.missing == []
    # Case does not matter; the missing ones keep the vacancy's spelling and order.
    case = await _score(session, [{"name": "PYTHON"}, {"name": "Rust"}, {"name": "Go"}])
    assert case.score == 33 and case.missing == ["Rust", "Go"]
    # Half rounds up (§6.8): (1·1 + 1·0.25) / 2 = 62.5 %.
    half = await _score(session, [{"name": "Python"}, {"name": "Docker", "min_years": 16}])
    assert half.score == 63
    # No skills or no skills of mine — no score.
    assert await _score(session, []) is None and await _score(session, None) is None
    assert await _score(session, [{"name": ""}]) is None
    assert await _score(session, skills, {}) is None


async def test_score_against_many(session) -> None:
    skills = [{"name": "Python"}, {"name": "Kafka"}]
    found = await score_against(session, skills, [MINE, {}, {"kafka": 1.0, "python": 2.0}])
    assert [m.score if m else None for m in found] == [50, None, 100]
    assert await score_against(session, skills, []) == []

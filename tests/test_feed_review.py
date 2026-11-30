"""The feed review's pure parts (spec 052): platform rules, targets, schemas and material."""

from datetime import UTC, datetime

import pytest

from vacancy_aggregator.db.models import Source, Vacancy, VacancyGroup
from vacancy_aggregator.feed_review import links, material, schemas, target
from vacancy_aggregator.feed_review.marks import _digest
from vacancy_aggregator.llm.config import FeedReviewSettings


def _source(platform: str = "hh") -> Source:
    return Source(id=platform, platform=platform, name=platform.upper())


def _vacancy(
    vacancy_id: int,
    group_id: int = 7,
    *,
    url: str | None = None,
    contacts: list[str] | None = None,
    source_id: str = "hh",
) -> Vacancy:
    return Vacancy(
        id=vacancy_id,
        source_id=source_id,
        external_id=str(vacancy_id),
        title=f"Вакансия {vacancy_id}",
        url=url,
        group_id=group_id,
        effective_metadata={"contacts": contacts or []},
        published_at=datetime(2026, 11, 1, tzinfo=UTC),
    )


def test_linkedin_and_hh_rules() -> None:
    assert links.is_linkedin("https://www.linkedin.com/jobs/1", {}, "")
    assert links.is_linkedin(None, {"tg": {"links": ["https://linkedin.com/x"]}}, "")
    assert links.is_linkedin(None, {}, "Подробнее: https://linkedin.com/jobs/2")
    assert not links.is_linkedin("https://hh.ru/vacancy/1", {}, "")
    assert links.is_hh("https://hh.ru/vacancy/1", None)
    assert links.is_hh(None, "hh")
    assert links.platform_of("https://hh.ru/vacancy/2") == "hh"
    assert links.platform_of("https://example.com") is None


def test_tailor_policy_comes_from_settings() -> None:
    settings = FeedReviewSettings(no_tailor_platforms=["hh", "telegram"])
    assert not links.tailor_allowed("hh", settings)
    assert not links.tailor_allowed("telegram", settings)
    assert links.tailor_allowed("talanto", settings)


def test_target_prefers_hh_then_contacts_then_canonical() -> None:
    hh = _vacancy(1, url="https://hh.ru/vacancy/1")
    contact = _vacancy(2, contacts=["@user"], source_id="talanto")
    plain = _vacancy(3, source_id="talanto")
    group = VacancyGroup(id=7, canonical_vacancy_id=3)
    sources = {"hh": _source(), "talanto": _source("talanto")}
    assert target.choose([plain, contact, hh], sources, group).reason == "hh"
    assert target.choose([plain, contact], sources, group).vacancy_id == 2
    assert target.choose([plain], sources, group).reason == "canonical"


def test_schemas_require_reasons_and_priorities() -> None:
    with pytest.raises(ValueError):
        schemas.FeedTriageItem(position_id=1, verdict="hide")
    with pytest.raises(ValueError):
        schemas.FeedDecisionReply(verdict="hide")
    with pytest.raises(ValueError):
        schemas.FeedDecisionReply(verdict="priority")
    reply = schemas.FeedDecisionReply(verdict="priority", priority=5, note="подходит")
    assert reply.priority == 5


def test_material_puts_resume_before_the_vacancy_and_trims() -> None:
    item = {
        "position_id": 1,
        "title": "Python",
        "company": "Acme",
        "metadata": {"skills": [{"name": "Python"}]},
        "metadata_origins": {"skills": "platform"},
        "target": {"title": "Python", "platform": "hh", "reason": "hh"},
    }
    text = material.build_decision_user_prompt(
        {"q": "python"},
        "РЕЗЮМЕ",
        item,
        "ОПИСАНИЕ",
        resume_chars=20,
        vacancy_chars=20,
        tailor_allowed=False,
    )
    assert text.index("РЕЗЮМЕ") < text.index("ОПИСАНИЕ")
    assert "недоступна" in text


def test_fingerprint_depends_on_members_and_revisions() -> None:
    same = _digest([(1, 0), (2, 0)])
    assert same == _digest([(1, 0), (2, 0)])
    assert same != _digest([(1, 1), (2, 0)])
    assert same != _digest([(1, 0)])

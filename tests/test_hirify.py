"""hirify parsing/mapping on DOM snapshots of the rendered site (no browser, no network)."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from vacancy_aggregator.connectors.hirify import (
    parse_ago,
    parse_cards,
    parse_detail,
    search_url,
    to_vacancy,
)
from vacancy_aggregator.connectors.registry import parse_search_url
from vacancy_aggregator.fields import validate_value

FIXTURES = Path(__file__).parent / "fixtures" / "hirify"
LIST = (FIXTURES / "list.html").read_text(encoding="utf-8")
NOW = datetime(2026, 10, 27, 12, 0, tzinfo=UTC)


def _vacancy(vacancy_id: str):
    card = next(c for c in parse_cards(LIST, NOW) if c.external_id == vacancy_id)
    html = (FIXTURES / f"detail-{vacancy_id}.html").read_text(encoding="utf-8")
    return to_vacancy(card, parse_detail(html, NOW))


def test_cards() -> None:
    cards = parse_cards(LIST, NOW)
    assert len(cards) == 15 and len({c.external_id for c in cards}) == 15
    first = cards[0]
    assert (first.external_id, first.title, first.path) == (
        "1212647",
        "Team Lead (Python, React)",
        "/jobs/1212647-team-lead-python-react",
    )
    assert all(c.updated_at is None or c.updated_at <= NOW for c in cards)
    assert sum(c.updated_at is not None for c in cards) >= 10
    assert parse_cards("<html><body>nothing</body></html>", NOW) == []


def test_vacancy_with_json_ld_and_salary() -> None:
    v = _vacancy("1212647")
    assert v.url == "https://hirify.me/jobs/1212647-team-lead-python-react"
    assert v.published_at is not None and v.published_at.tzinfo is not None
    m = v.metadata
    assert m["company"] == "Lucky Hunter" and m["seniority"] == "lead"
    assert (m["salary_from"], m["salary_to"], m["salary_currency"]) == (400000, 500000, "RUB")
    assert m["work_format"] == ["hybrid"] and m["employment"] == "full"
    assert v.description_text and "<" not in v.description_text
    for key, value in m.items():
        validate_value(key, value)


def test_labelled_fields_and_countries() -> None:
    m = _vacancy("1294593").metadata
    assert m["company"] == "BETBY" and m["english_level"] == "B1"
    assert m["seniority"] == "middle" and m["hirify.grades"] == ["middle", "senior"]
    assert m["work_format"] == ["remote"] and m["hirify.work_format"] == "remote (только Europe)"
    assert {"Serbia", "Spain", "Armenia"} <= set(m["location"])  # all of them, not "+4 еще"
    assert {"name": "kafka"} in m["skills"]


def test_salary_with_only_the_upper_bound() -> None:
    m = _vacancy("1273835").metadata
    assert "salary_from" not in m
    assert (m["salary_to"], m["salary_currency"], m["salary_period"]) == (7000, "EUR", "year")


def test_vacancy_without_json_ld_uses_the_dom() -> None:
    v = _vacancy("1321274")
    assert v.title == "AWS Python Developer"
    assert v.description_text and "Lafayette" in v.description_text
    assert v.metadata["hirify.tldr"].startswith("AWS Python Developer")
    assert "company" not in v.metadata  # "Company hidden"
    assert v.metadata["english_level"] == "B2"


def test_hidden_company_date_is_the_header_time() -> None:
    """No JSON-LD `JobPosting` there: the header shows the publication, not the site's bump."""
    v = _vacancy("1321274")
    assert v.published_at == NOW - timedelta(minutes=59)  # "59 минут назад" in the header


@pytest.mark.parametrize(
    ("text", "delta"),
    [
        ("20 минут назад", timedelta(minutes=20)),
        ("обновлено минуту назад", timedelta(minutes=1)),
        ("2 часа назад", timedelta(hours=2)),
        ("3 дня назад", timedelta(days=3)),
        ("вчера", timedelta(days=1)),
        ("только что", timedelta(0)),
    ],
)
def test_parse_ago(text: str, delta: timedelta) -> None:
    assert parse_ago(text, NOW) == NOW - delta


def test_parse_ago_rejects_other_text() -> None:
    assert parse_ago("fulltime", NOW) is None


def test_search_url_passes_params() -> None:
    assert search_url({"search": "python"}) == "https://hirify.me/?search=python"
    params = {"search": "data engineer", "work_format": ["remote", "hybrid"], "grade": "senior"}
    assert search_url(params, 3) == (
        "https://hirify.me/?search=data+engineer&work_format=remote%2Chybrid&grade=senior&page=3"
    )


def test_parse_search_url_keeps_comma_values() -> None:
    url = "https://hirify.me/?work_format=remote%2Chybrid&skills=python&page=2"
    params = parse_search_url("hirify", url)
    assert params == {"work_format": "remote,hybrid", "skills": "python"}
    assert search_url(params) == "https://hirify.me/?work_format=remote%2Chybrid&skills=python"


def test_archived_page() -> None:
    html = (FIXTURES / "archived-1281372.html").read_text(encoding="utf-8")
    detail = parse_detail(html, NOW)
    assert detail is not None and detail["archived"]
    card = parse_cards(LIST, NOW)[0]
    item = to_vacancy(card, detail)
    assert item.is_archived and item.title == "Python-разработчик (AsyncIO/Kafka)"
    # The header says "обновлено 1 месяц назад" — the site's bump, not a publication date.
    assert item.published_at is None

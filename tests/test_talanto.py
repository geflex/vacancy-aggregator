"""talanto parsing/mapping on DOM snapshots of the rendered site (no browser, no network)."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from vacancy_aggregator.connectors.talanto import (
    Card,
    parse_ago,
    parse_cards,
    parse_detail,
    parse_salary,
    search_url,
    to_vacancy,
)
from vacancy_aggregator.fields import validate_value

FIXTURES = Path(__file__).parent / "fixtures" / "talanto"
NOW = datetime(2026, 10, 27, 12, 0, tzinfo=UTC)


def _vacancy(short_id: str):
    path = FIXTURES / f"detail-{short_id}.html"
    detail = parse_detail(path.read_text(encoding="utf-8"), NOW)
    card = Card(external_id=f"{short_id}-uuid", path=f"/jobs/{short_id}-uuid", title="")
    return to_vacancy(card, detail)


def test_cards() -> None:
    cards = parse_cards((FIXTURES / "list.html").read_text(encoding="utf-8"))
    assert len(cards) == 24 and len({c.external_id for c in cards}) == 24
    assert all(len(c.external_id) == 36 and c.path == f"/jobs/{c.external_id}" for c in cards)
    assert parse_cards("<html><body>nothing</body></html>") == []


FIXTURE_IDS = ["98a99ea0", "5321679b", "19671b73", "33605bb5", "222212c9", "e28bd071", "df65fba4"]


def test_remote_vacancy() -> None:
    v = _vacancy("98a99ea0")
    assert v.title == "Python-разработчик" and v.published_at == NOW - timedelta(days=6)
    m = v.metadata
    assert m["company"] == "Эвотор" and m["seniority"] == "middle"
    assert m["employment"] == "full" and m["work_format"] == ["remote"]
    assert "location" not in m  # "Где: Удалённо" repeats the format
    assert {"name": "FastAPI"} in m["skills"] and "salary_from" not in m  # "Не указана"
    assert v.description_text and "Python" in v.description_text


@pytest.mark.parametrize("short_id", FIXTURE_IDS)
def test_all_fixtures_validate(short_id: str) -> None:
    v = _vacancy(short_id)
    assert v.title and v.published_at and v.description_text
    for key, value in v.metadata.items():
        validate_value(key, value)


def test_contract_salary_range() -> None:
    m = _vacancy("5321679b").metadata
    assert m["company"] == "RedLab" and m["employment"] == "project"
    assert m["seniority"] == "senior" and m["location"] == ["Россия"]
    assert (m["salary_from"], m["salary_to"], m["salary_currency"]) == (200000, 250000, "RUB")


def test_office_and_city() -> None:
    m = _vacancy("19671b73").metadata
    assert m["company"] == "Сбер" and m["work_format"] == ["office"]
    assert m["location"] == ["г Москва"] and "seniority" not in m  # "Уровень: —"


def test_locked_company_is_dropped() -> None:
    m = _vacancy("33605bb5").metadata
    assert "company" not in m  # "•••••••" + "Boost"
    assert (m["salary_from"], m["salary_to"], m["salary_currency"]) == (8341, 15016, "USD")
    assert m["work_format"] == ["remote"] and "location" not in m  # "Remote +1"


def test_closed_vacancy_is_not_a_vacancy() -> None:
    """The closed page has no live vacancy data. fetch_one handles its HTTP status."""
    html = (FIXTURES / "closed-d09db42f.html").read_text(encoding="utf-8")
    assert parse_detail(html, NOW) is None


@pytest.mark.parametrize("status", [200, 410])
async def test_closed_page_http_status_distinguishes_miss_from_gone(monkeypatch, status):
    from unittest.mock import AsyncMock, MagicMock, Mock

    from vacancy_aggregator.connectors import talanto
    from vacancy_aggregator.connectors.base import GoneError, StoredVacancy

    html = (FIXTURES / "closed-d09db42f.html").read_text(encoding="utf-8")
    browser = MagicMock()
    browser.return_value.__aenter__.return_value.content = AsyncMock(return_value=html)
    monkeypatch.setattr(talanto, "browser_context", browser)
    monkeypatch.setattr(talanto, "open_start", AsyncMock(return_value=Mock(status=status)))
    stored = StoredVacancy("d09db42f", None, "Developer", None)
    connector = talanto.TalantoConnector()
    if status == 410:
        with pytest.raises(GoneError, match="410"):
            await connector.fetch_one(Mock(), stored)
    else:
        assert await connector.fetch_one(Mock(), stored) is None


def test_hybrid() -> None:
    m = _vacancy("222212c9").metadata
    assert m["work_format"] == ["hybrid"] and "location" not in m


def test_empty_facts_and_more_locations() -> None:
    m = _vacancy("e28bd071").metadata  # format "—", level "—"
    assert "work_format" not in m and m["employment"] == "full"
    assert m["location"] == ["Бангалор, Индия"]
    assert _vacancy("df65fba4").metadata["location"] == ["Мадрид, Испания"]  # "+1" dropped


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("200 000 – 250 000 ₽", (200000, 250000, "RUB")),
        ("от 2 318$", (2318, None, "USD")),
        ("До 220 000 ₽", (None, 220000, "RUB")),
        ("33 333 – 50 000 INR", (33333, 50000, "INR")),
        ("1 602 €", (1602, None, "EUR")),
    ],
)
def test_parse_salary(text: str, expected) -> None:
    s = parse_salary(text.replace(" ", " "))
    assert (s["salary_from"], s["salary_to"], s["salary_currency"], s["salary_period"]) == (
        *expected,
        "month",
    )


@pytest.mark.parametrize(
    ("text", "delta"),
    [
        ("7 дн. назад", timedelta(days=7)),
        ("3 ч. назад", timedelta(hours=3)),
        ("15 мин. назад", timedelta(minutes=15)),
        ("вчера", timedelta(days=1)),
    ],
)
def test_parse_ago(text: str, delta: timedelta) -> None:
    assert parse_ago(text, NOW) == NOW - delta


def test_search_url() -> None:
    assert search_url({"q": "data engineer", "period": "week"}) == (
        "https://talanto.work/?q=data+engineer&period=week"
    )
    assert search_url({}) == "https://talanto.work/"

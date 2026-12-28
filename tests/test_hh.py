"""hh parsing/mapping on DOM snapshots of the rendered site (no browser, no network)."""

from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from vacancy_aggregator.config.models import HhParams
from vacancy_aggregator.connectors.hh import (
    parse_cards,
    parse_detail,
    parse_salary,
    search_url,
    to_vacancy,
)
from vacancy_aggregator.connectors.registry import parse_search_url
from vacancy_aggregator.fields import validate_value

FIXTURES = Path(__file__).parent / "fixtures" / "hh"
SEARCH = (FIXTURES / "search.html").read_text(encoding="utf-8")
MAG = (FIXTURES / "search-magritte.html").read_text(encoding="utf-8")


def _vacancy(vacancy_id: str, search: str = SEARCH):
    card = next(c for c in parse_cards(search) if c.external_id == vacancy_id)
    html = (FIXTURES / f"vacancy-{vacancy_id}.html").read_text(encoding="utf-8")
    return to_vacancy(card, parse_detail(html))


def test_search_url_passes_params() -> None:
    params = {"text": "python dev", "area": [1, 2], "search_field": ["name", "description"],
              "period": 7, "only_with_salary": True}  # fmt: skip
    url = search_url(params, page=2)
    assert url.startswith("https://hh.ru/search/vacancy?")
    assert parse_qs(urlsplit(url).query) == {
        "text": ["python dev"],
        "order_by": ["publication_time"],
        "area": ["1", "2"],
        "search_field": ["name", "description"],
        "search_period": ["7"],
        "only_with_salary": ["true"],
        "page": ["2"],
    }
    assert search_url({}) == "https://hh.ru/search/vacancy?order_by=publication_time"


def test_cards() -> None:
    cards = parse_cards(SEARCH)
    assert len(cards) == 50 and len({c.external_id for c in cards}) == 50
    assert cards[0].external_id == "138858145"
    assert cards[0].title == "Senior Python Backend-разработчик"
    assert parse_cards("<html><body>nothing</body></html>") == []


def test_vacancy_page() -> None:
    v = _vacancy("138858145")
    assert v.url == "https://hh.ru/vacancy/138858145" and not v.is_archived
    assert v.published_at is not None and v.published_at.tzinfo is not None
    assert v.description_text and "Nepsell" in v.description_text
    m = v.metadata
    assert m["company"] == "Nepsell" and m["location"] == ["Москва"]
    assert m["hh.country"] == "RU"  # spec 022 §3.1 p.2
    assert (m["salary_from"], m["salary_currency"], m["salary_period"], m["salary_gross"]) == (
        400000,
        "RUB",
        "month",
        False,
    )
    assert m["experience_min"] == 6 and m["hh.experience"] == "более 6 лет"
    assert m["employment"] == "full" and m["work_format"] == ["remote"]
    assert m["seniority"] == "senior" and {"name": "FastAPI"} in m["skills"]
    for key, value in m.items():
        validate_value(key, value)


def test_part_time_and_upper_salary_bound() -> None:
    m = _vacancy("138493506").metadata
    assert m["employment"] == "part" and m["experience_min"] == 1
    assert "salary_from" not in m and m["salary_to"] == 200000


def test_project_remote_or_hybrid_without_salary() -> None:
    m = _vacancy("138856360").metadata
    assert m["employment"] == "project" and m["work_format"] == ["remote", "hybrid"]
    assert m["experience_min"] == 3 and "salary_from" not in m


def test_magritte_cards() -> None:
    cards = parse_cards(MAG)
    assert len(cards) == 20 and len({c.external_id for c in cards}) == 20
    assert cards[0].external_id == "139550387"
    assert cards[0].title == "Специалист по сквозной аналитике / Data-Analytics Engineer"


def test_magritte_header_and_exact_salary() -> None:
    """Spec 035 §3.2-§3.3: terms and schedule moved, `200 000 ₽` is a fixed salary."""
    m = _vacancy("139550387", MAG).metadata
    assert m["employment"] == "full" and m["work_format"] == ["office"]
    assert m["experience_min"] == 3 and m["hh.experience"] == "3–6 лет"
    assert m["hh.schedule"] == "5 / 2" and m["hh.working_hours"] == "8"
    assert m["hh.hiring_formats"] == "Трудовой договор"
    assert (m["salary_from"], m["salary_to"], m["salary_currency"]) == (200000, 200000, "RUB")
    for key, value in m.items():
        validate_value(key, value)


def test_magritte_range_salary_without_hiring_format() -> None:
    m = _vacancy("139718943", MAG).metadata
    assert m["employment"] == "full" and m["work_format"] == ["office"]
    assert m["experience_min"] == 0 and m["hh.experience"] == "не требуется"
    assert (m["salary_from"], m["salary_to"], m["salary_currency"]) == (2500, 4000, "BYN")
    assert "hh.hiring_formats" not in m and m["hh.country"] == "BY"


def test_magritte_hybrid_without_salary() -> None:
    m = _vacancy("132524202", MAG).metadata
    assert m["work_format"] == ["hybrid"] and m["experience_min"] == 3
    assert "salary_from" not in m and "salary_to" not in m


def test_magritte_office_and_hybrid() -> None:
    m = _vacancy("139675003", MAG).metadata
    assert m["work_format"] == ["hybrid", "office"]
    assert m["hh.hiring_formats"] == "Трудовой договор"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("от 400 000 ₽ за месяц, на руки", (400000, None, "RUB", "month", False)),
        ("от 3 000 до 4 500 $ за месяц, до вычета налогов", (3000, 4500, "USD", "month", True)),
        ("до 1 500 € за час", (None, 1500, "EUR", "hour", None)),
        ("200 000 ₽", (200000, 200000, "RUB", "month", None)),
        ("200 000 – 300 000 ₽", (200000, 300000, "RUB", "month", None)),
        ("2 500 – 4 000 Br", (2500, 4000, "BYN", "month", None)),
    ],
)
def test_parse_salary(text: str, expected) -> None:
    s = parse_salary(text)
    assert (s["salary_from"], s["salary_to"], s["salary_currency"], s["salary_period"],
            s["salary_gross"]) == expected  # fmt: skip


def test_parse_salary_without_amount() -> None:
    assert parse_salary("Уровень дохода не указан") == {}
    assert parse_salary(None) == {}


def test_parse_search_url_round_trips_params() -> None:
    url = (
        "https://spb.hh.ru/search/vacancy?text=Python+developer&area=1&area=2&search_period=7"
        "&search_field=name&order_by=relevance&page=3&hhtmFrom=main"
    )
    params = parse_search_url("hh", url)
    assert params == {
        "text": "Python developer",
        "area": [1, 2],
        "period": "7",
        "search_field": "name",
    }
    assert HhParams.model_validate(params).search_field == ["name"]  # one value saved as scalar
    assert search_url(params) == (
        "https://hh.ru/search/vacancy?order_by=publication_time&text=Python+developer"
        "&area=1&area=2&search_period=7&search_field=name"
    )


def test_parse_search_url_rejects_other_sites() -> None:
    with pytest.raises(ValueError, match=r"^это не ссылка на hh\.ru$"):
        parse_search_url("hh", "https://talanto.work/?q=python")
    with pytest.raises(ValueError, match=r"hh\.ru"):
        parse_search_url("hh", "https://evilhh.ru/search/vacancy")
    with pytest.raises(ValueError):
        parse_search_url("telegram", "https://t.me/x")


def test_archived_page() -> None:
    html = (FIXTURES / "vacancy-archived-138399907.html").read_text(encoding="utf-8")
    detail = parse_detail(html)
    assert detail is not None and detail["archived"]
    card = parse_cards(SEARCH)[0]
    v = to_vacancy(card, detail)
    assert v.is_archived and "Python Developer" in v.title


async def test_failed_tab_keeps_direct_link_and_warns_without_traceback(monkeypatch, caplog):
    import logging
    from unittest.mock import AsyncMock, Mock

    from vacancy_aggregator.connectors import hh
    from vacancy_aggregator.connectors.base import RunContext

    monkeypatch.setattr(hh, "pause", AsyncMock())
    page = Mock()
    page.context.expect_page.side_effect = TimeoutError("no tab")
    ctx = RunContext(
        Mock(platform="hh"),
        Mock(),
        Mock(),
        [],
        None,
        Mock(),
        1,
        AsyncMock(),
        logging.getLogger("test.hh"),
    )
    feed = hh.HhFeedScraper(ctx, page, Mock(), set(), Mock(), 0)
    vacancy = await feed._open(hh.Card("42", "Python"))
    assert vacancy.partially_fetched and vacancy.url == f"{hh.BASE}/vacancy/42"
    (record,) = caplog.records
    assert record.levelno == logging.WARNING and record.exc_info is None
    assert record.message == vacancy.error
    assert "42" in record.message and "no tab" in record.message

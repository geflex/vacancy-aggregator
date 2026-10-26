"""hh mapping on recorded page states (no browser, no network)."""

import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from vacancy_aggregator.connectors.base import ConnectorError
from vacancy_aggregator.connectors.hh import (
    parse_state,
    search_page,
    search_url,
    to_vacancy,
    vacancy_detail,
)
from vacancy_aggregator.domain.fields import validate_value

FIXTURES = Path(__file__).parent / "fixtures" / "hh"
SEARCH = json.loads((FIXTURES / "search.json").read_text(encoding="utf-8"))
STATES = json.loads((FIXTURES / "vacancies.json").read_text(encoding="utf-8"))


def _vacancies():
    items, _ = search_page(SEARCH)
    return {
        str(item["vacancyId"]): to_vacancy(
            item,
            vacancy_detail(STATES[str(item["vacancyId"])])
            if str(item["vacancyId"]) in STATES
            else None,
        )
        for item in items
    }


def test_search_url_passes_params() -> None:
    params = {"text": "python dev", "area": [1, 2], "search_field": ["name", "description"],
              "period": 7, "only_with_salary": True}  # fmt: skip
    url = search_url(params, page=2)
    assert url.startswith("https://hh.ru/search/vacancy?")
    query = parse_qs(urlsplit(url).query)
    assert query == {
        "text": ["python dev"],
        "order_by": ["publication_time"],
        "area": ["1", "2"],
        "search_field": ["name", "description"],
        "search_period": ["7"],
        "only_with_salary": ["true"],
        "page": ["2"],
    }
    assert search_url({}) == "https://hh.ru/search/vacancy?order_by=publication_time"


def test_search_page() -> None:
    items, has_next = search_page(SEARCH)
    assert len(items) == 4 and has_next
    with pytest.raises(ConnectorError):
        search_page({"vacancyView": {}})
    with pytest.raises(ConnectorError):
        parse_state(None)


def test_all_vacancies_valid() -> None:
    vacancies = _vacancies()
    assert len(vacancies) == 4
    for v in vacancies.values():
        assert v.url == f"https://hh.ru/vacancy/{v.external_id}"
        assert v.published_at is not None and v.published_at.tzinfo is not None
        assert v.metadata["company"] and v.metadata["location"] == ["Москва"]
        for key, value in v.metadata.items():
            validate_value(key, value)  # normalized fields have valid types/enums


def test_detail_gives_description_and_fields() -> None:
    v = _vacancies()["136962831"]
    assert v.description_html and "<p>" in v.description_html
    assert v.description_text and "<" not in v.description_text and "&lt;" not in v.description_text
    assert not v.is_archived
    m = v.metadata
    assert m["company"] == "Хантфлоу"
    assert (m["salary_from"], m["salary_currency"], m["salary_period"]) == (350000, "RUB", "month")
    assert "salary_to" not in m and m["salary_gross"] is False
    assert m["experience_min"] == 6 and m["hh.experience"] == "moreThan6"
    assert m["work_format"] == ["office"] and m["employment"] == "full"
    assert m["seniority"] == "senior"
    assert {"name": "Python"} in m["skills"] and {"name": "FastAPI"} in m["skills"]
    assert m["hh.address"].startswith("Москва")


def test_side_job_remote_gross() -> None:
    m = _vacancies()["138802300"].metadata
    assert m["work_format"] == ["remote"] and m["employment"] == "part"
    assert m["salary_gross"] is True and m["experience_min"] == 1


def test_search_item_without_detail() -> None:
    v = _vacancies()["138366564"]
    assert v.description_text is None
    assert v.metadata["work_format"] == ["remote"]
    assert v.metadata["experience_min"] == 6

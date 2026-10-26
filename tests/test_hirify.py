"""hirify payload decoding and mapping on recorded pages (no browser, no network)."""

import json
from pathlib import Path

from vacancy_aggregator.connectors.hirify import (
    detail_of,
    list_page,
    parse_nuxt_data,
    search_url,
    to_vacancy,
)
from vacancy_aggregator.domain.fields import validate_value

FIXTURES = Path(__file__).parent / "fixtures" / "hirify"


def _payload(name: str) -> dict:
    return parse_nuxt_data((FIXTURES / name).read_text(encoding="utf-8"))


LIST = list_page(_payload("list.json"))
DETAILS = {
    p.stem.removeprefix("detail-"): detail_of(_payload(p.name), p.stem.removeprefix("detail-"))
    for p in FIXTURES.glob("detail-*.json")
}


def _vacancies():
    assert LIST is not None
    return {
        str(item["id"]): to_vacancy(item, DETAILS.get(str(item["id"]))) for item in LIST["data"]
    }


def test_parse_nuxt_data_handles_devalue_markers() -> None:
    text = json.dumps(
        [
            ["ShallowReactive", 1],
            {"data": 2, "n": -1},
            ["Reactive", 3],
            {"d": 4, "xs": 5},
            ["Date", "2026-10-24T08:55:52.000Z"],
            [6, 6],
            "a",
        ]
    )
    assert parse_nuxt_data(text) == {
        "data": {"d": "2026-10-24T08:55:52.000Z", "xs": ["a", "a"]},
        "n": None,
    }


def test_list_page_and_details_found() -> None:
    assert LIST is not None and LIST["last_page"] > 1 and len(LIST["data"]) == 4
    assert set(DETAILS) == {"1311828", "1239538", "1207129"}
    assert all(d is not None for d in DETAILS.values())
    assert detail_of(_payload("detail-1311828.json"), "1") is None


def test_mapping_is_valid() -> None:
    for vid, v in _vacancies().items():
        assert v.external_id == vid
        assert v.url and v.url.startswith(f"https://hirify.me/jobs/{vid}-")
        assert v.published_at is not None and v.published_at.tzinfo is not None
        assert not v.is_archived
        for key, value in v.metadata.items():
            validate_value(key, value)  # normalized fields have valid types/enums
        if vid in DETAILS:
            assert v.description_html and "<" in v.description_html
            assert v.description_text and "<" not in v.description_text
        else:
            assert v.description_text is None


def test_premium_vacancy_hides_company_placeholder() -> None:
    v = _vacancies()["1311828"]
    assert "company" not in v.metadata
    assert v.metadata["hirify.premium"] is True
    assert v.description_html and "%hirify_" not in v.description_html
    assert v.metadata["salary_currency"] == "GBP"
    assert v.metadata["salary_period"] == "year"
    assert v.metadata["work_format"] == ["hybrid"]
    assert v.metadata["english_level"] == "B2"
    assert v.metadata["location"] == ["Великобритания"]
    assert {"name": "python"} in v.metadata["skills"]


def test_salary_without_period_is_monthly_and_grades() -> None:
    v = _vacancies()["1207129"]
    assert v.metadata["company"] == "ВШЭ (НИУ)"
    assert v.metadata["salary_from"] == 300000 and "salary_to" not in v.metadata
    assert v.metadata["salary_currency"] == "RUB"
    assert v.metadata["salary_period"] == "month"
    assert v.metadata["seniority"] == "senior"
    assert v.metadata["hirify.grades"] == ["senior", "lead"]
    assert v.metadata["work_format"] == ["hybrid", "remote"]


def test_onsite_maps_to_office() -> None:
    v = _vacancies()["1239538"]
    assert v.metadata["company"] == "CareeRoom"
    assert v.metadata["work_format"] == ["hybrid", "office"]
    assert v.metadata["employment"] == "full"


def test_search_url_passes_params() -> None:
    assert search_url({"search": "python"}) == "https://hirify.me/?search=python"
    params = {"search": "data engineer", "work_format": ["remote", "hybrid"], "grade": "senior"}
    url = search_url(params, 3)
    assert url == (
        "https://hirify.me/?search=data+engineer&work_format=remote%2Chybrid&grade=senior&page=3"
    )

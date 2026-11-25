"""HireHi parsing/mapping on DOM snapshots of the rendered site (spec 035 §4)."""

from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from vacancy_aggregator.connectors import hirehi
from vacancy_aggregator.connectors.registry import parse_search_url
from vacancy_aggregator.fields import validate_value

FIXTURES = Path(__file__).parent / "fixtures" / "hirehi"
LIST = (FIXTURES / "list.html").read_text(encoding="utf-8")


def _vacancy(vacancy_id: str):
    card = next((c for c in hirehi.parse_cards(LIST) if c.external_id == vacancy_id), None)
    # The exact-salary vacancy is not on the first catalogue page; its detail is enough.
    card = card or hirehi.Card(vacancy_id, f"/development/x-{vacancy_id}", "")
    html = (FIXTURES / f"detail-{vacancy_id}.html").read_text(encoding="utf-8")
    item = hirehi.from_inputs(hirehi.web_inputs("hirehi", vacancy_id, html, card))
    assert item is not None
    return item


def test_search_url_is_a_catalogue_page() -> None:
    url = hirehi.search_url({"profession": "python", "level": ["senior"], "format": "гибрид"}, 2)
    assert url.startswith("https://hirehi.ru/vacancies/python?")
    assert parse_qs(urlsplit(url).query) == {
        "level": ["senior"],
        "format": ["гибрид"],
        "page": ["2"],
    }
    assert hirehi.search_url({"profession": "python"}) == "https://hirehi.ru/vacancies/python"
    assert hirehi.search_url({}) == "https://hirehi.ru/"


def test_search_url_rejects_robots_forbidden_params() -> None:
    url = hirehi.search_url({"profession": "python", "search": "python", "sort": "date"})
    assert url == "https://hirehi.ru/vacancies/python"


def test_cards() -> None:
    cards = hirehi.parse_cards(LIST)
    assert len(cards) == 51 and len({c.external_id for c in cards}) == 51
    assert cards[0].external_id == "257334"
    assert cards[0].title == "product engineer in ground transportation"
    assert cards[0].published_at is not None and cards[0].published_at.tzinfo is not None
    assert hirehi.parse_cards("<html><body>nothing</body></html>") == []


def test_remote_vacancy_without_salary() -> None:
    v = _vacancy("257334")
    m = v.metadata
    assert m["company"] == "Distribusion Technologies"
    assert m["work_format"] == ["remote"] and m["location"] == ["Германия"]
    assert m["employment"] == "full" and m["experience_min"] == 3
    assert m["seniority"] == "senior" and m["english_level"] == "C1"
    assert "salary_from" not in m
    assert m["hirehi.country"] == "Германия"
    assert m["hirehi.specialization"] == ["Python"] and m["hirehi.category"] == "Разработка"
    assert v.description_text and "Distribusion" in v.description_text
    assert v.published_at is not None and v.published_at.hour == 20  # JSON-LD without a zone is UTC
    assert v.url.endswith("/development/product-engineer-in-ground-transportation-257334")
    for key, value in m.items():
        validate_value(key, value)


def test_approximate_salary() -> None:
    m = _vacancy("256057").metadata
    assert (m["salary_from"], m["salary_to"], m["salary_currency"]) == (461500, 461500, "RUB")
    assert m["hirehi.salary_approx"] is True
    assert m["work_format"] == ["hybrid"] and m["location"] == ["Варшава"]
    assert m["english_level"] == "B2" and m["hirehi.country"] == "Польша"


def test_exact_salary_has_no_approx_flag() -> None:
    m = _vacancy("247286").metadata
    assert (m["salary_from"], m["salary_to"]) == (530705, 530705)
    assert "hirehi.salary_approx" not in m
    assert m["skills"]


def test_description_keeps_section_headings() -> None:
    v = _vacancy("247286")
    html = v.description_html or ""
    order = [html.index(f"<h3>{name}</h3>") for name in ("Описание", "Задачи", "Требования")]
    assert order == sorted(order)
    assert html.index("<h3>Условия</h3>") > order[-1]
    assert "<h3>Навыки</h3>" not in html and "<h3>Компания</h3>" not in html
    text = v.description_text or ""
    assert text.startswith("Описание\n")
    assert "\nЗадачи\n" in text and "\nТребования\n" in text and "\nУсловия\n" in text
    assert "\nНавыки\n" not in text and "\nКомпания\n" not in text


def test_404_is_not_a_vacancy() -> None:
    assert hirehi.parse_detail((FIXTURES / "404.html").read_text(encoding="utf-8")) is None


@pytest.mark.parametrize(
    ("url", "external_id"),
    [
        ("https://hirehi.ru/development/foo-257334", "257334"),
        ("https://hirehi.ru/foo-257334/?x=1", "257334"),
    ],
)
def test_vacancy_ref(url: str, external_id: str) -> None:
    ref = hirehi.vacancy_ref(url)
    assert ref is not None and ref[0] == external_id
    assert ref[1] == f"https://hirehi.ru/{url.split('hirehi.ru/')[1].split('?')[0]}".rstrip("/")


def test_vacancy_ref_rejects_other_pages() -> None:
    assert hirehi.vacancy_ref("https://hirehi.ru/companies/hays") is None
    assert hirehi.vacancy_ref("https://evil.ru/development/foo-257334") is None


def test_parse_search_url_keeps_profession() -> None:
    params = parse_search_url("hirehi", "https://hirehi.ru/vacancies/python?page=2&level=senior")
    assert params == {"profession": "python", "level": "senior"}
    assert hirehi.search_url(params) == "https://hirehi.ru/vacancies/python?level=senior"


def test_search_urls_per_preset() -> None:
    from vacancy_aggregator.config import parse_config
    from vacancy_aggregator.connectors.registry import search_urls

    source = parse_config(
        "keywords: [python]\n"
        "sources:\n"
        "  - {id: hirehi, platform: hirehi, params: {profession: python},"
        " param_presets: [{level: senior}]}\n",
        Path("settings.yaml"),
    ).settings.sources[0]
    assert search_urls(source) == [
        ("level: senior", "https://hirehi.ru/vacancies/python?level=senior")
    ]


def test_archived_page() -> None:
    html = (FIXTURES / "detail-257334.html").read_text(encoding="utf-8")
    archived = html.replace("</body>", "<div>Вакансия в архиве</div></body>")
    card = hirehi.Card("257334", "/development/x-257334", "")
    item = hirehi.from_inputs(hirehi.web_inputs("hirehi", "257334", archived, card))
    assert item is not None and item.is_archived

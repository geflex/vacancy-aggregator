from pathlib import Path

import httpx
import pytest
from ruamel.yaml import YAML

from vacancy_aggregator.api.app import create_app
from vacancy_aggregator.extract import extract_metadata
from vacancy_aggregator.extract.mentions import find_mentions, utf16_offsets
from vacancy_aggregator.extract.salary import extract_salary
from vacancy_aggregator.skills.registry import parse_registry

FIXTURES = Path(__file__).parent / "fixtures" / "extract"
CASES = [
    (path.stem, i, case)
    for path in sorted(FIXTURES.glob("*.yaml"))
    for i, case in enumerate(YAML(typ="safe").load(path.read_text(encoding="utf-8")))
]


@pytest.mark.parametrize(("corpus", "index", "case"), CASES, ids=[f"{c}-{i}" for c, i, _ in CASES])
def test_corpus(corpus: str, index: int, case: dict) -> None:
    result = extract_metadata(case["text"])
    for field, expected in (case.get("expected") or {}).items():
        if field == "tags_include_only":
            continue
        assert result.get(field) == expected, f"{field}: {result.get(field)!r} != {expected!r}"
    for tag in case.get("tags_include", []):
        assert tag in result.get("tags", []), f"tag {tag!r} missing in {result.get('tags')}"
    for skill in case.get("skills_include", []):
        assert skill in result.get("skills", []), f"{skill!r} missing in {result.get('skills')}"
    for field in case.get("absent", []):
        assert field not in result, f"{field} should be absent, got {result[field]!r}"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("от 3000$", {"salary_from": 3000, "salary_currency": "USD"}),
        ("до 250к ₽ net", {"salary_to": 250000, "salary_currency": "RUB", "salary_gross": False}),
        ("Зарплата: 200 000 – 250 000 руб.", {"salary_from": 200000, "salary_to": 250000}),
        ("Ставка 25-35 $/h", {"salary_from": 25, "salary_to": 35, "salary_period": "hour"}),
        ("вилка 300-400к", {"salary_from": 300000, "salary_to": 400000}),
        ("1,5k USD", {"salary_from": 1500}),
        ("Оплата: 500 $ за задачу", {"salary_from": 500, "salary_period": "unit"}),
        ("$30 per item", {"salary_from": 30, "salary_period": "unit"}),
    ],
)
def test_salary_forms(text: str, expected: dict) -> None:
    result = extract_salary(text)
    assert {k: result.get(k) for k in expected} == expected


@pytest.mark.parametrize(
    "text",
    [
        "Опыт 3-5 лет",
        "сумма 5 штук",
        "в тг 5 раз",
        "Офис на 2 этаже",
        "2026 год",
        "100% компенсация больничных",
        "Компенсация обучения 50 %",
        "Оплата 2 раза в месяц",
        "We've raised $781M in funding and our last valuation was $22B",
        "Компания привлекла 5 млн $ инвестиций",
    ],
)
def test_no_false_salary(text: str) -> None:
    assert extract_salary(text) == {}


def test_skill_list_validation() -> None:
    import pytest

    from vacancy_aggregator.fields import InvalidFieldValue, skill_list, validate_value

    skills = [{"name": "Python", "min_years": 3}, {"name": "Kafka", "optional": True}]
    assert validate_value("skills", skills) == skills
    for bad in (
        ["Python"],
        [{"name": ""}],
        [{"name": "Go", "min_years": -1}],
        [{"name": "Go", "x": 1}],
    ):
        with pytest.raises(InvalidFieldValue):
            validate_value("skills", bad)
    assert skill_list(["Python", " ", "Python", "SQL"]) == [{"name": "Python"}, {"name": "SQL"}]
    assert skill_list(None) is None


def test_mentions_positions_in_utf16() -> None:
    registry = parse_registry({"skills": [{"name": "Python", "synonyms": ["питон"]}]})
    text = "🚀 Python, удалённо, Москва\nEnglish B2, от 3000$, питон"
    found = {
        (m.field, m.value, text.encode("utf-16-le")[m.start * 2 : m.end * 2].decode("utf-16-le"))
        for m in find_mentions(text, registry)
    }
    assert found == {
        ("skills", "Python", "Python"),
        ("skills", "Python", "питон"),
        ("work_format", "remote", "удалённо"),
        ("location", "Москва", "Москва"),
        ("place", "Москва", "Москва"),  # spec 022 §3.2
        ("english_level", "B2", "B2"),
        ("salary_currency", "USD", "$"),
    }
    assert utf16_offsets("a🚀b") == [0, 1, 3, 4]


async def test_extract_api() -> None:
    app = create_app(frontend_dist=None, sync_on_start=False)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        r = await c.post("/api/extract", json={"text": "от 250 000 до 300 000 ₽, пишите @hr_anna"})
    assert r.status_code == 200
    body = r.json()
    assert body["metadata"]["salary_from"] == 250000
    assert body["metadata"]["contacts"] == ["@hr_anna"]
    assert {"field": "salary_currency", "value": "RUB", "start": 22, "end": 23} in body["mentions"]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # B63: "proficiency" is a caption, not a level
        (
            "English proficiency: Good communication in English, with the ability to explain "
            "technical topics",
            None,
        ),
        ("Proficient English", "C1"),
        ("Native or bilingual proficiency in English", "native"),
        # B63: "родн" inside "международной"
        (
            "Английский на уровне чтения отраслевых исследований и международной статистики",
            None,
        ),
        ("Родной английский", "native"),
        ("Английский — свободный", "C1"),
        # a line that is only a level: a picked fragment (spec 008 §3), a value under a caption
        ("B1+", "B1"),
        ("уровень B2", "B2"),
        ("Английский:\nC1", "C1"),
        ("English proficiency at В2-С2 level", "B2"),  # Cyrillic В, С
        ("Python 3.12", None),
    ],
)
def test_english_level(text: str, expected: str | None) -> None:
    assert extract_metadata(text).get("english_level") == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # B64: whom the vacancy mentors is not its grade
        ("Python-разработчик\nМенторство младших разработчиков", None),
        ("Python-разработчик\nНаставничество над младшими коллегами", None),
        ("Backend Engineer\nMentoring junior engineers and code review", None),
        ("Backend Engineer\nMentoring junior engineers, senior level", "senior"),
        ("Младший аналитик\nОбучение новых сотрудников", "junior"),
        ("Аналитик\nМы ищем младшего аналитика", "junior"),
    ],
)
def test_seniority(text: str, expected: str | None) -> None:
    assert extract_metadata(text).get("seniority") == expected


def test_no_mentored_grade_mention() -> None:
    registry = parse_registry({"skills": []})
    found = find_mentions("Менторство младших разработчиков", registry)
    assert not [m for m in found if m.field == "seniority"]

from pathlib import Path

import pytest
from ruamel.yaml import YAML

from vacancy_aggregator.extract import extract_metadata
from vacancy_aggregator.extract.salary import extract_salary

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

    from vacancy_aggregator.domain.fields import InvalidFieldValue, skill_list, validate_value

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

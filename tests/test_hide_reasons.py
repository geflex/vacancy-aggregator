"""Spec 029 §3.1: reasons, the fields they watch and «only better»."""

import importlib.util
from pathlib import Path

import pytest

from vacancy_aggregator.config.models import HidingSettings
from vacancy_aggregator.domain import hide_reasons
from vacancy_aggregator.domain.hide_reasons import (
    REASONS,
    SALARY,
    TEXT,
    field_value,
    improved,
    watched,
    watched_reasons,
)


def salary(f=None, t=None, currency="RUB", period="month") -> dict:
    return {"from": f, "to": t, "currency": currency, "period": period}


def test_salary_is_one_field() -> None:
    metadata = {"salary_from": 100, "salary_currency": "RUB", "salary_period": "month"}
    assert field_value(metadata, SALARY) == salary(100)
    assert field_value({}, SALARY) is None


def test_better_salary() -> None:
    assert improved(SALARY, salary(100, 200), salary(100, 250))
    assert improved(SALARY, salary(100), salary(150))
    assert improved(SALARY, salary(100), salary(100, 200))  # the upper bound appeared
    assert improved(SALARY, None, salary(100))  # a salary appeared
    assert not improved(SALARY, salary(100, 200), salary(90, 180))
    assert not improved(SALARY, salary(100), None)
    # Another currency or period cannot be compared: it counts as a change.
    assert improved(SALARY, salary(100), salary(1, currency="USD"))


def test_better_experience_english_format() -> None:
    assert improved("experience_min", 6, 3)
    assert improved("experience_min", 6, None)
    assert not improved("experience_min", 3, 6)
    assert improved("english_level", "C1", "B2")
    assert improved("english_level", "B2", None)
    assert not improved("english_level", "B1", "C1")
    assert not improved("english_level", None, "B2")
    assert improved("work_format", ["office"], ["office", "remote"])
    assert not improved("work_format", ["remote"], ["hybrid", "remote"])


def test_ambiguous_fields_count_any_change() -> None:
    for name in ("seniority", "skills", "employment", "place", TEXT):
        assert improved(name, "a", "b")


def test_values_are_comparable() -> None:
    skills = {"skills": [{"name": "Python"}, {"name": "Go", "extracted": True}]}
    assert field_value(skills, "skills") == ["Go", "Python"]
    assert field_value({"work_format": ["remote", "hybrid"]}, "work_format") == ["hybrid", "remote"]
    assert field_value({"seniority": ""}, "seniority") is None


def test_watched_fields_follow_the_settings() -> None:
    hiding = HidingSettings.model_validate({"return": "any", "reasons": {"requirements": "off"}})
    assert watched(["salary", "requirements", "company"], hiding) == {SALARY: "salary"}
    assert watched(["experience"], hiding) == {
        "experience_min": "experience",
        "seniority": "experience",
    }
    assert "requirements" not in watched_reasons(hiding)
    assert "company" not in watched_reasons(hiding) and "other" not in watched_reasons(hiding)
    assert list(REASONS)[:2] == ["salary", "experience"]


@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        (["pl"], ["pl", "ru"], True),  # a Russian version added
        (["pl"], ["en"], True),  # translated
        (["pl"], ["de"], False),  # another language, not an allowed one
        (["ru"], ["ru", "en"], False),  # was allowed already
        (["pl"], None, False),  # not determined is no better
    ],
)
def test_better_language_is_an_allowed_one_appearing(old, new, expected) -> None:
    assert hide_reasons.improved("language", old, new, ["ru", "en"]) is expected


def test_english_and_language_are_two_reasons() -> None:
    """Spec 030 §3: the English level required and the language of the text."""
    assert hide_reasons.REASONS["english"].fields == ("english_level",)
    assert hide_reasons.REASONS["language"].fields == ("language",)


def _migration_0035():
    path = (
        Path(hide_reasons.__file__).parents[1]
        / "db"
        / "migrations"
        / "versions"
        / "0035_vacancy_language.py"
    )
    spec = importlib.util.spec_from_file_location("m0035", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("hide_reasons=salary,language&notes=has", "hide_reasons=salary,english&notes=has"),
        ("hide_reasons=language%2Cother", "hide_reasons=english%2Cother"),
        ("q=language&hide_reasons=stack", "q=language&hide_reasons=stack"),
    ],
)
def test_migration_renames_the_reason_in_saved_filters(query: str, expected: str) -> None:
    assert _migration_0035()._rename_reason(query, "language", "english") == expected

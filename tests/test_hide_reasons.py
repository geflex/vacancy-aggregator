"""Spec 029 §3.1: reasons, the fields they watch and «only better»."""

from vacancy_aggregator.config.models import HidingSettings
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

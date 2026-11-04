"""The divergence report: what changes in a resume between two profiles (spec 017 §7)."""

import copy
from datetime import date

from vacancy_aggregator.cv.divergence import divergence, text_diff
from vacancy_aggregator.cv.model import Profile
from vacancy_aggregator.cv.resolve import resolve
from vacancy_aggregator.skills.registry import parse_registry

REGISTRY = parse_registry(
    {
        "categories": [
            {"name": "Фреймворки", "en": "Frameworks"},
            {"name": "СУБД", "en": "Databases"},
        ],
        "skills": [
            {"name": "FastAPI", "categories": ["Фреймворки"]},
            {"name": "Django", "categories": ["Фреймворки"]},
            {"name": "PostgreSQL", "categories": ["СУБД"]},
        ],
    }
)
TODAY = date(2026, 11, 3)


def T(ru, en=None):
    return {"ru": ru, "en": en}


BASE = {
    "name": T("Иван"),
    "companies": [
        {
            "id": "acme",
            "name": "Acme",
            "start": "2022-01",
            "end": "2023-12",
            "positions": [{"level": "senior"}],
            "stack": ["FastAPI", "PostgreSQL"],
            "projects": [{"id": "p1", "text": T("Платёжный шлюз")}],
            "achievements": [
                {"id": "a1", "text": T("Ускорил API")},
                {"id": "a2", "text": T("Внедрил CI")},
            ],
        }
    ],
}
OVERRIDES = {"lang": "ru", "level": "senior"}


def _resolve(document):
    return resolve(Profile.model_validate(document), OVERRIDES, REGISTRY, TODAY)


def _report(old_doc, new_doc, overrides=OVERRIDES):
    old = resolve(Profile.model_validate(old_doc), overrides, REGISTRY, TODAY)
    new = resolve(Profile.model_validate(new_doc), overrides, REGISTRY, TODAY)
    return divergence(old.cv, new.cv, old.issues, new.issues)


def test_same_profile_is_empty() -> None:
    assert _report(BASE, copy.deepcopy(BASE)).empty


def test_achievements_projects_and_stack() -> None:
    new = copy.deepcopy(BASE)
    company = new["companies"][0]
    company["achievements"][0]["text"] = T("Ускорил API в 3 раза")
    company["achievements"].pop(1)
    company["achievements"].append({"id": "a3", "text": T("Наставничество")})
    company["projects"][0]["text"] = T("Платёжный шлюз v2")
    company["stack"] = ["FastAPI", "Django", "PostgreSQL"]
    report = _report(BASE, new)
    seen = {(c.kind, c.what, c.before, c.after) for c in report.changes}
    assert ("changed", "Acme — достижение", "Ускорил API", "Ускорил API в 3 раза") in seen
    assert ("removed", "Acme — достижение", "Внедрил CI", None) in seen
    assert ("added", "Acme — достижение", None, "Наставничество") in seen
    assert ("changed", "Acme — проект", "Платёжный шлюз", "Платёжный шлюз v2") in seen
    assert ("changed", "Acme — стек", "FastAPI, PostgreSQL", "FastAPI, Django, PostgreSQL") in seen
    assert report.skills_added == ["Django"] and report.skills_removed == []
    assert all(c.section == "Опыт" for c in report.changes)


def test_companies_and_dates() -> None:
    new = copy.deepcopy(BASE)
    new["companies"][0]["end"] = "2024-06"
    new["companies"].append(
        {
            "id": "beta",
            "name": "Beta",
            "start": "2024-07",
            "positions": [{"level": "senior"}],
            "stack": [],
            "achievements": [{"id": "b1", "text": T("Сделал")}],
        }
    )
    report = _report(BASE, new)
    kinds = {(c.kind, c.what) for c in report.changes}
    assert ("added", "Beta") in kinds and ("changed", "Acme — даты") in kinds
    back = _report(new, BASE)
    assert ("removed", "Beta") in {(c.kind, c.what) for c in back.changes}


def test_orphaned_override_and_new_errors() -> None:
    overrides = {**OVERRIDES, "companies": {"acme": {"achievements": {"a2": {"text": T("Свой")}}}}}
    new = copy.deepcopy(BASE)
    new["companies"][0]["achievements"].pop(1)  # a2 is gone, its override is an orphan
    report = _report(BASE, new, overrides)
    assert report.orphans and "a2" in report.orphans[0]
    # A text without a translation in the variant's language is a new validation error.
    en = {**OVERRIDES, "lang": "en"}
    with_en = copy.deepcopy(BASE)
    for item in with_en["companies"][0]["achievements"] + with_en["companies"][0]["projects"]:
        item["text"]["en"] = "x"
    with_en["name"]["en"] = "Ivan"
    broken = copy.deepcopy(with_en)
    broken["companies"][0]["achievements"][0]["text"]["en"] = None
    assert _report(with_en, broken, en).new_errors


def test_text_diff() -> None:
    assert text_diff("a\nb", "a\nb") == "" and text_diff(None, "x") == ""
    diff = text_diff("a\nb\nc", "a\nB\nc")
    assert "-b" in diff and "+B" in diff and diff.startswith("--- было")

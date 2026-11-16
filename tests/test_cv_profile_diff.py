"""What differs between two profile documents (spec 024 §4)."""

import copy
from typing import Any

import pytest

from vacancy_aggregator.cv import model
from vacancy_aggregator.cv import profile_diff as module
from vacancy_aggregator.cv.model import Profile
from vacancy_aggregator.cv.profile_diff import profile_diff


def T(ru: str, en: str) -> dict[str, str]:
    return {"ru": ru, "en": en}


BASE: dict[str, Any] = {
    "name": T("Иван", "Ivan"),
    "location": "msk",
    "contacts": [{"id": "c1", "kind": "email", "label": "a@b.c"}],
    "locations": [
        {"id": "msk", "name": T("Москва", "Moscow")},
        {"id": "spb", "name": T("СПб", "SPb")},
    ],
    "title": T("Разработчик", "Engineer"),
    "about": T("О себе", "About"),
    "companies": [
        {
            "id": "acme",
            "name": "Acme",
            "location": "msk",
            "start": "2022-01",
            "end": "2023-12",
            "positions": [{"id": "senior", "title": T("Сеньор", "Senior")}],
            "stack": ["FastAPI", "PostgreSQL"],
            "projects": [{"id": "p1", "text": T("Проект", "Project")}],
            "achievements": [
                {
                    "id": "a1",
                    "text": T("Сделал", "Did"),
                    "wordings": [{"id": "w1", "label": "коротко", "text": T("Сд.", "D.")}],
                    "skills": ["FastAPI"],
                },
                {"id": "a2", "text": T("Ещё", "More"), "project": "p1"},
            ],
        },
        {"id": "beta", "name": "Beta", "start": "2020-01"},
    ],
    "education": [{"id": "e1", "name": T("МГУ", "MSU"), "start": 2010, "end": 2015}],
    "languages": [{"id": "l1", "name": T("Английский", "English"), "level": T("B2", "B2")}],
    "skill_categories": [
        {"id": "fw", "name": T("Фреймворки", "Frameworks"), "skills": ["FastAPI"]}
    ],
    "skill_options": {"FastAPI": {"alias": "FA"}},
    "core_skills": ["Python"],
}


def diff(change: Any) -> Any:
    old = copy.deepcopy(BASE)
    new = copy.deepcopy(old)
    change(new)
    return profile_diff(Profile.model_validate(old), Profile.model_validate(new))


def test_same_documents_give_nothing() -> None:
    assert diff(lambda d: None).changes == []


def test_achievement_text_changes_in_one_language() -> None:
    def change(d: dict) -> None:
        d["companies"][0]["achievements"][0]["text"]["en"] = "Did a lot"

    [c] = diff(change).changes
    assert c.kind == "changed" and c.section == "Опыт"
    assert c.what == "Acme — достижение «Сделал» (EN)"
    assert (c.before, c.after) == ("Did", "Did a lot")


def test_both_languages_are_separate_rows() -> None:
    changes = diff(lambda d: d.update(about=T("Новое", "New"))).changes
    assert [c.what for c in changes] == ["«О себе» (RU)", "«О себе» (EN)"]


def test_added_and_removed_elements() -> None:
    def change(d: dict) -> None:
        achievements = d["companies"][0]["achievements"]
        achievements.pop(0)
        achievements.append({"id": "a3", "text": T("Новое", "New")})

    kinds = {(c.kind, c.what, c.before or c.after) for c in diff(change).changes}
    assert ("added", "Acme — достижение", "Новое") in kinds
    assert ("removed", "Acme — достижение", "Сделал") in kinds


def test_renamed_company_is_a_change_not_a_replacement() -> None:
    def change(d: dict) -> None:
        d["companies"][0]["name"] = "Acme Inc"

    [c] = diff(change).changes
    assert (c.kind, c.what, c.before, c.after) == (
        "changed",
        "Acme Inc — название",
        "Acme",
        "Acme Inc",
    )


def test_order_is_reported() -> None:
    companies = diff(lambda d: d["companies"].reverse()).changes
    assert [c.what for c in companies] == ["порядок изменён"]
    assert companies[0].section == "Опыт"

    def stack(d: dict) -> None:
        d["companies"][0]["stack"].reverse()

    [c] = diff(stack).changes
    assert c.what == "Acme — стек — порядок изменён"


def test_values_are_shown_by_name() -> None:
    [c] = diff(lambda d: d.update(location="spb")).changes
    assert (c.before, c.after) == ("Москва", "СПб")

    def present(d: dict) -> None:
        d["companies"][0]["end"] = None

    [c] = diff(present).changes
    assert c.kind == "changed" and c.after == "по настоящее время"


def _set(path: list[Any], value: Any) -> Any:
    def change(d: dict) -> None:
        node: Any = d
        for key in path[:-1]:
            node = node[key]
        node[path[-1]] = value

    return change


COMPANY = ["companies", 0]
ACHIEVEMENT = [*COMPANY, "achievements", 0]
EVERY_FIELD = [
    (["name", "ru"], "x", "Шапка"),
    (["location"], "spb", "Шапка"),
    (["contacts", 0, "kind"], "phone", "Шапка"),
    (["contacts", 0, "label"], "x", "Шапка"),
    (["contacts", 0, "url"], "x", "Шапка"),
    (["contacts", 0, "off_by_default"], True, "Шапка"),
    (["about", "en"], "x", "Шапка"),
    (["title", "ru"], "x", "Шапка"),
    ([*COMPANY, "name"], "x", "Опыт"),
    ([*COMPANY, "location"], "spb", "Опыт"),
    ([*COMPANY, "start"], "2021-01", "Опыт"),
    ([*COMPANY, "end"], "2024-01", "Опыт"),
    ([*COMPANY, "positions", 0, "title", "ru"], "x", "Опыт"),
    ([*COMPANY, "positions"], [{"id": "lead", "title": T("x", "y")}], "Опыт"),
    ([*COMPANY, "stack"], ["FastAPI"], "Опыт"),
    ([*COMPANY, "projects", 0, "text", "ru"], "x", "Опыт"),
    ([*ACHIEVEMENT, "text", "ru"], "x", "Опыт"),
    ([*ACHIEVEMENT, "wordings", 0, "text", "ru"], "x", "Опыт"),
    ([*ACHIEVEMENT, "wordings", 0, "label"], "x", "Опыт"),
    ([*ACHIEVEMENT, "wordings"], [], "Опыт"),
    ([*ACHIEVEMENT, "skills"], ["PostgreSQL"], "Опыт"),
    ([*COMPANY, "achievements", 1, "project"], None, "Опыт"),
    (["education", 0, "name", "ru"], "x", "Образование"),
    (["education", 0, "qualification"], T("x", "y"), "Образование"),
    (["education", 0, "location"], "msk", "Образование"),
    (["education", 0, "start"], 2011, "Образование"),
    (["education", 0, "end"], 2016, "Образование"),
    (["languages", 0, "name", "en"], "x", "Языки"),
    (["languages", 0, "level", "en"], "C1", "Языки"),
    (["skill_categories", 0, "name", "ru"], "x", "Навыки"),
    (["skill_categories", 0, "skills"], ["Django"], "Навыки"),
    (["skill_options", "FastAPI", "alias"], "F", "Навыки"),
    (["skill_options", "FastAPI", "hide_in_skills"], True, "Навыки"),
    (["skill_options", "FastAPI", "hide_in_stacks"], True, "Навыки"),
    (["skill_options", "FastAPI", "exclude"], True, "Навыки"),
    (["skill_options", "Django"], {"exclude": True}, "Навыки"),
    (["core_skills"], ["Go"], "Навыки"),
    (["locations", 0, "name", "ru"], "x", "Справочники"),
    (["labels"], {"experience": T("x", "y")}, "Справочники"),
]


@pytest.mark.parametrize(("path", "value", "section"), EVERY_FIELD, ids=lambda v: str(v)[:40])
def test_every_field_is_reported_in_its_section(path, value, section) -> None:
    report = diff(_set(path, value))
    assert report.changes, f"{path} dropped out of the report"
    assert {c.section for c in report.changes} == {section}


def test_every_profile_field_is_captioned() -> None:
    assert set(Profile.model_fields) == set(module._TOP)
    for name in (
        "Contact",
        "Location",
        "Position",
        "Wording",
        "Company",
        "Project",
        "Achievement",
        "Education",
        "Language",
        "SkillCategory",
        "SkillOptions",
    ):
        cls = getattr(model, name)
        missing = {f for f in cls.model_fields if f != "id" and (name, f) not in module._FIELDS}
        assert not missing, f"{name}: {missing}"


def test_a_field_without_a_caption_goes_to_other(monkeypatch) -> None:
    monkeypatch.delitem(module._FIELDS, ("Company", "stack"))

    def change(d: dict) -> None:
        d["companies"][0]["stack"] = ["Go"]

    [c] = diff(change).changes
    assert c.section == "Прочее" and "stack" in c.what

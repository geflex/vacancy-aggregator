"""The summary of a variant's own edits (spec 009 §4.5)."""

from test_cv import PROFILE, T

from vacancy_aggregator.cv.edits import summarize
from vacancy_aggregator.cv.model import clean


def edits(own: dict):
    return summarize(clean(own), PROFILE)


def test_no_edits_and_lang_level_are_not_edits() -> None:
    assert edits({}).count == 0
    e = edits({"lang": "en", "level": "lead"})
    assert (e.count, e.summary) == (0, [])


def test_acceptance_example() -> None:
    """Spec 009 §12 п. 10: two hidden achievements, one reorder, a title in two languages."""
    e = edits(
        {
            "title": T("Заголовок", "Title"),
            "companies": {
                "acme": {
                    "achievements": {"ui": {"include": False}, "cache": {"include": False}},
                    "achievement_order": ["mid", "lead"],
                }
            },
        }
    )
    assert e.count == 4
    assert e.summary == ["заголовок", "достижения: скрыто 2, порядок 1"]


def test_sections_kinds_and_single_kinds() -> None:
    group = PROFILE.skill_categories[0].id
    e = edits(
        {
            "about": T("О себе"),
            "company_order": ["old", "acme"],
            "companies": {
                "old": {"include": False, "stack": {"Kafka": False, "Go": True}},
                "acme": {"stack": {"React": True}, "stack_order": ["Redis"]},
            },
            "skills": {"React": {"exclude": True}, "Jira": {"exclude": False, "alias": "JIRA"}},
            "skill_categories": {
                group: {"include": False, "skills": {"Go": True}},
                "mine": {"name": T("Своя")},
            },
            "category_order": ["mine", group],
            "skill_order": {group: ["Redis"]},
            "languages": {"en": {"level": T("C1", "C1")}},
            "layout": {"justify": False, "section_breaks": {"skills": True, "education": True}},
        }
    )
    assert e.summary == [
        "о себе",
        "компании: скрыто 1, порядок",
        "стеки компаний: скрыто 1, показано 1, добавлено 1, порядок 1",
        "настройки навыков: исключено 1, включено 1, псевдоним 1",
        "группы навыков: скрыто 1, добавлено 1, порядок",
        "навыки в группах: добавлено 1, порядок 1",
        "языки: уровень 1",
        "вёрстка: выравнивание, разрывы разделов 2",
    ]
    assert e.count == 19


def test_show_projects_is_a_company_edit() -> None:
    """«Показ проектов» is a company's setting now (spec 010 §5), counted with its number."""
    e = edits({"companies": {"acme": {"show_projects": False}, "old": {"show_projects": True}}})
    assert e.count == 2
    assert e.summary == ["проекты: показ проектов 2"]


def test_orphans_are_counted() -> None:
    e = edits({"companies": {"gone": {"include": True}}, "contacts": {"x": {"include": False}}})
    assert e.summary == ["компании: показано 1", "контакты: скрыто 1"]

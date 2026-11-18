"""Comparing two resumes: the report, the edits and the ordered lists (spec 032)."""

from test_cv import PROFILE, REGISTRY, TODAY, T

from vacancy_aggregator.cv.compare import ordered_lists, resume_diff
from vacancy_aggregator.cv.edits import details, effective, from_items, mark_shared
from vacancy_aggregator.cv.model import clean, merge
from vacancy_aggregator.cv.resolve import resolve


def run(overrides: dict):
    return resolve(PROFILE, clean(overrides), REGISTRY, TODAY)


def test_same_resumes_have_no_differences() -> None:
    left, right = run({}), run({})
    report = resume_diff(left.cv, right.cv)
    assert report.empty
    assert report.changes == []


def test_achievements_page_break_and_order() -> None:
    right = run(
        {
            "companies": {
                "acme": {
                    "achievements": {"ui": {"include": False}},
                    "achievement_order": ["cache", "mid", "ui"],
                    "page_break": True,
                }
            }
        }
    )
    report = resume_diff(run({}).cv, right.cv)
    seen = {(c.kind, c.what, c.before, c.after) for c in report.changes}
    assert ("removed", "Acme — достижение", "Ускорил таблицу", None) in seen
    assert (
        "changed",
        "Acme — порядок достижений",
        "Переработал алгоритм, Внедрил кэш",
        "Внедрил кэш, Переработал алгоритм",
    ) in seen
    assert ("changed", "Acme — разрыв страницы", "нет", "да") in seen


def test_layout_and_language() -> None:
    right = run({"lang": "en", "layout": {"justify": False, "template": "builtin:html"}})
    report = resume_diff(run({}).cv, right.cv)
    seen = {(c.section, c.what, c.before, c.after) for c in report.changes}
    assert ("Резюме", "язык", "ru", "en") in seen
    assert ("Вёрстка", "выравнивание", "да", "нет") in seen
    assert ("Вёрстка", "шаблон PDF", "builtin:latex", "builtin:html") in seen


def test_company_order_is_reported() -> None:
    right = run({"company_order": ["old", "acme"]})
    report = resume_diff(run({}).cv, right.cv)
    assert ("changed", "порядок компаний", "Acme, OldCo", "OldCo, Acme") in {
        (c.kind, c.what, c.before, c.after) for c in report.changes
    }


def test_edits_by_element() -> None:
    items = details(
        clean(
            {
                "title": T("Свой заголовок"),
                "companies": {"acme": {"achievements": {"ui": {"include": False}}}},
            }
        ),
        PROFILE,
    )
    title = next(i for i in items if i.ref == "title")
    assert (title.section, title.element, title.after) == (
        "заголовок",
        "заголовок",
        "Свой заголовок",
    )
    hidden = next(i for i in items if i.ref == "companies.acme.achievements.ui.include")
    assert (hidden.section, hidden.kind, hidden.element) == (
        "достижения",
        "скрыто",
        "Ускорил таблицу",
    )
    edits = from_items(items)
    assert edits.count == 2
    assert edits.summary == ["заголовок", "достижения: скрыто 1"]


def test_effective_splits_own_and_inherited_and_keeps_the_last_value() -> None:
    parent = clean({"companies": {"acme": {"achievements": {"ui": {"include": False}}}}})
    child = clean({"companies": {"acme": {"achievements": {"ui": {"include": True}}}}})
    merged = merge(parent, child)
    items = effective(merged, child, parent, PROFILE)
    shown = [i for i in items if i.ref == "companies.acme.achievements.ui.include"]
    assert len(shown) == 1
    assert shown[0].own and shown[0].after == "показано" and shown[0].before == "скрыто"
    inherited = effective(parent, {}, parent, PROFILE)
    assert not inherited[0].own


def test_shared_edits_are_marked_by_place_and_value() -> None:
    left = details(clean({"title": T("Заголовок")}), PROFILE)
    same = details(clean({"title": T("Заголовок")}), PROFILE)
    other = details(clean({"title": T("Другой")}), PROFILE)
    mark_shared(left, same)
    assert left[0].shared
    mark_shared(left, other)
    assert not left[0].shared


def _achievements_list(left, right):
    companies = ordered_lists(left.cv, right.cv)[0]
    row = next(r for r in companies.rows if r.key == "acme")
    return next(c for c in row.children if c.key == "achievements:acme")


def test_aligned_rows_put_the_same_achievement_on_one_line() -> None:
    right = run({"companies": {"acme": {"achievement_order": ["cache", "mid", "ui"]}}})
    achievements = _achievements_list(run({}), right)
    assert achievements.order_changed
    assert [i.key for i in achievements.left] == ["mid", "ui", "cache"]
    assert [i.key for i in achievements.right] == ["cache", "mid", "ui"]
    assert [r.left.key for r in achievements.rows if r.left] == ["mid", "ui", "cache"]
    assert all(r.right is not None for r in achievements.rows)


def test_right_only_achievement_follows_its_predecessor() -> None:
    right = run({"companies": {"acme": {"achievements": {"lead": {"include": True}}}}})
    achievements = _achievements_list(run({}), right)
    assert not achievements.order_changed
    only = next(r for r in achievements.rows if r.left is None and r.right is not None)
    assert only.right is not None and only.right.key == "lead"
    assert [i.key for i in achievements.right] == ["lead", "mid", "ui", "cache"]


def test_company_order_alignment() -> None:
    right = run({"company_order": ["old", "acme"]})
    companies = ordered_lists(run({}).cv, right.cv)[0]
    assert companies.order_changed
    assert [i.key for i in companies.left] == ["acme", "old"]
    assert [i.key for i in companies.right] == ["old", "acme"]
    assert [r.left.key for r in companies.rows if r.left] == ["acme", "old"]


def test_aliased_skill_is_matched_by_its_canonical_key() -> None:
    right = run({"skills": {"React": {"alias": "R"}}})
    companies = ordered_lists(run({}).cv, right.cv)[0]
    row = next(r for r in companies.rows if r.key == "acme")
    stack = next(c for c in row.children if c.key == "stack:acme")
    assert not stack.order_changed
    react = next(r for r in stack.rows if r.left and r.left.key == "react")
    assert react.right is not None and react.right.text == "R"
    assert react.left.changed and react.right.changed

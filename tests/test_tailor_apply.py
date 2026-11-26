"""Spec 037 §5.2: accepted suggestions are written into the variant's own overrides."""

from test_tailor_material import ctx

from vacancy_aggregator.tailor import material
from vacancy_aggregator.tailor.schema import RawSuggestion, TailorReply


def applied(items: list[dict], **kwargs):
    c = ctx(**kwargs)
    reply = TailorReply(suggestions=[RawSuggestion(**item) for item in items])
    suggestions, _ = material.validate(reply, c)
    return material.apply_values(c, suggestions)


def test_title_and_about() -> None:
    assert applied([{"kind": "title", "text": "Инженер"}]) == {"title": {"ru": "Инженер"}}
    assert applied([{"kind": "title", "text": "Senior-разработчик"}]) == {}
    assert applied([{"kind": "about", "text": "Новый текст"}]) == {"about": {"ru": "Новый текст"}}


def test_company_include() -> None:
    assert applied([{"kind": "company_hide", "company_id": "old"}]) == {
        "companies": {"old": {"include": False}}
    }
    # The base hides it already: showing it is the variant's own choice.
    assert applied(
        [{"kind": "company_show", "company_id": "old"}],
        inherited={"companies": {"old": {"include": False}}},
    ) == {"companies": {"old": {"include": True}}}


def test_position_one_choice() -> None:
    assert applied([{"kind": "position", "company_id": "acme", "position_id": "middle"}]) == {
        "companies": {"acme": {"position": "middle"}}
    }
    # The first position is the base's choice: not stored as its own.
    assert applied([{"kind": "position", "company_id": "acme", "position_id": "senior"}]) == {}
    assert applied([{"kind": "position", "company_id": "acme", "text": "Python-инженер"}]) == {
        "companies": {"acme": {"position_text": {"ru": "Python-инженер"}}}
    }
    # Own text and a chosen position are one choice: the later one drops the other.
    c = ctx(overrides={"companies": {"acme": {"position": "middle"}}})
    reply = TailorReply(
        suggestions=[
            RawSuggestion(kind="position", company_id="acme", text="Свой текст"),
        ]
    )
    suggestions, _ = material.validate(reply, c)
    assert material.apply_values(c, suggestions) == {
        "companies": {"acme": {"position_text": {"ru": "Свой текст"}}}
    }


def test_stack_add_remove_and_base_prune() -> None:
    assert applied(
        [{"kind": "stack", "company_id": "acme", "skills_add": ["Go"], "skills_remove": ["Jira"]}]
    ) == {"companies": {"acme": {"stack": {"Go": True, "Jira": False}}}}
    # Already removed in the base: removing is nothing to store.
    inherited = {"companies": {"acme": {"stack": {"Jira": False}}}}
    assert (
        applied(
            [{"kind": "stack", "company_id": "acme", "skills_remove": ["Jira"]}],
            inherited=inherited,
        )
        == {}
    )


def test_achievement_include_text_and_wording() -> None:
    assert applied(
        [{"kind": "achievement_hide", "company_id": "acme", "achievement_id": "cache"}]
    ) == {"companies": {"acme": {"achievements": {"cache": {"include": False}}}}}
    assert applied(
        [
            {
                "kind": "achievement_text",
                "company_id": "acme",
                "achievement_id": "mid",
                "text": "Свой",
            }
        ]
    ) == {"companies": {"acme": {"achievements": {"mid": {"text": {"ru": "Свой"}}}}}}
    assert applied(
        [
            {
                "kind": "achievement_wording",
                "company_id": "acme",
                "achievement_id": "mid",
                "wording_id": "w-lead",
            }
        ]
    ) == {"companies": {"acme": {"achievements": {"mid": {"wording": "w-lead"}}}}}
    # Own text equals the main wording shown in the base: nothing to store.
    assert (
        applied(
            [
                {
                    "kind": "achievement_text",
                    "company_id": "acme",
                    "achievement_id": "mid",
                    "text": "Переработал алгоритм",
                }
            ]
        )
        == {}
    )
    # A chosen wording replaces the own text; the main one takes it back.
    c = ctx(overrides={"companies": {"acme": {"achievements": {"mid": {"text": {"ru": "Свой"}}}}}})
    reply = TailorReply(
        suggestions=[
            RawSuggestion(
                kind="achievement_wording",
                company_id="acme",
                achievement_id="mid",
                wording_id="w-lead",
            )
        ]
    )
    suggestions, _ = material.validate(reply, c)
    assert material.apply_values(c, suggestions) == {
        "companies": {"acme": {"achievements": {"mid": {"wording": "w-lead"}}}}
    }


def test_achievement_order() -> None:
    assert applied([{"kind": "achievement_order", "company_id": "acme", "order": ["cache"]}]) == {
        "companies": {"acme": {"achievement_order": ["cache", "mid"]}}
    }


def test_skill_hide_and_order() -> None:
    assert applied([{"kind": "skill_hide", "name": "FastAPI"}]) == {
        "skills": {"FastAPI": {"hide_in_skills": True}}
    }
    # A skill without a mention is hidden by default: showing it is the variant's own choice.
    assert applied([{"kind": "skill_show", "name": "Go"}]) == {
        "skills": {"Go": {"hide_in_skills": False}}
    }
    assert applied(
        [{"kind": "skill_order", "category_id": "backend", "order": ["Redis", "FastAPI"]}]
    ) == {"skill_order": {"backend": ["Redis", "FastAPI", "PostgreSQL"]}}


def test_group_name_hide_and_skills() -> None:
    assert applied([{"kind": "group_name", "category_id": "tools", "text": "Прочее"}]) == {
        "skill_categories": {"tools": {"name": {"ru": "Прочее"}}}
    }
    assert applied([{"kind": "group_hide", "category_id": "tools"}]) == {
        "skill_categories": {"tools": {"include": False}}
    }
    assert applied(
        [
            {
                "kind": "group_skills",
                "category_id": "tools",
                "skills_add": ["Go"],
                "skills_remove": ["Jira"],
            }
        ]
    ) == {"skill_categories": {"tools": {"skills": {"Go": True, "Jira": False}}}}


def test_group_order() -> None:
    assert applied([{"kind": "group_order", "order": ["tools", "backend"]}]) == {
        "category_order": ["tools", "backend"]
    }
    # Already the natural order.
    assert applied([{"kind": "group_order", "order": ["backend", "tools"]}]) == {}


def test_group_new_and_delete() -> None:
    result = applied(
        [{"kind": "group_new", "name": "Данные", "skills": ["Go", "Redis"], "after": "backend"}]
    )
    assert result == {
        "skill_categories": {
            "own-7-1": {"name": {"ru": "Данные"}, "skills": {"Go": True, "Redis": True}}
        },
        "category_order": ["backend", "own-7-1", "tools"],
    }
    # A new group at the end needs no order.
    assert "category_order" not in applied(
        [{"kind": "group_new", "name": "Данные", "skills": ["Go"]}]
    )
    # A profile group is hidden, not removed.
    assert applied([{"kind": "group_delete", "category_id": "tools"}]) == {
        "skill_categories": {"tools": {"include": False}}
    }
    # The variant's own group goes with its order.
    own = {
        "skill_categories": {"own": {"name": {"ru": "Своё"}, "skills": {"Redis": True}}},
        "skill_order": {"own": ["Redis"]},
        "category_order": ["backend", "own"],
    }
    assert applied([{"kind": "group_delete", "category_id": "own"}], overrides=own) == {
        "category_order": ["backend"]
    }


def test_values_returning_the_base_are_not_stored() -> None:
    inherited = {"title": {"ru": "Инженер"}, "companies": {"old": {"include": False}}}
    assert applied([{"kind": "title", "text": "Инженер"}], inherited=inherited) == {}
    assert applied([{"kind": "company_hide", "company_id": "old"}], inherited=inherited) == {}

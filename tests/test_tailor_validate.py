"""Spec 037 §3: the checker turns the model's flat suggestions into valid ones or warnings."""

from test_tailor_material import ctx

from vacancy_aggregator.tailor.material import validate
from vacancy_aggregator.tailor.schema import RawSuggestion, TailorReply


def check(items: list[dict], **kwargs):
    reply = TailorReply(suggestions=[RawSuggestion(**item) for item in items])
    return validate(reply, ctx(**kwargs))


def kinds(suggestions) -> list[str]:
    return [s.kind for s in suggestions]


def test_title_and_about() -> None:
    suggestions, warnings = check(
        [
            {"kind": "title", "text": "Senior Python-разработчик"},
            {"kind": "title", "text": "Не изменилось"},
            {"kind": "about", "text": "Другой текст", "reason": "ближе к вакансии"},
        ]
    )
    assert kinds(suggestions) == ["title", "about"]
    assert suggestions[0].before == "Senior-разработчик"
    assert suggestions[0].target == "Переписать заголовок"
    assert suggestions[1].after == "Другой текст"
    assert warnings == [
        {"kind": "title", "reason": "это свойство уже меняется другим предложением"}
    ]


def test_title_length_and_markup() -> None:
    suggestions, warnings = check(
        [
            {"kind": "title", "text": "x" * 161},
            {"kind": "title", "text": "**Senior**"},
        ]
    )
    assert suggestions == []
    assert len(warnings) == 2


def test_about_not_in_resume() -> None:
    profile = ctx().profile.model_copy(update={"about": type(ctx().profile.about)()})
    import vacancy_aggregator.tailor.material as material

    c = ctx()
    empty = material.Context(
        profile=profile,
        overrides=c.overrides,
        own=c.own,
        inherited=c.inherited,
        resolution=material.resolve(profile, c.overrides, c.registry, c.today),
        registry=c.registry,
        lang=c.lang,
        today=c.today,
    )
    reply = TailorReply(suggestions=[RawSuggestion(kind="about", text="Новое")])
    suggestions, warnings = validate(reply, empty)
    assert suggestions == []
    assert "нет «О себе»" in warnings[0]["reason"]


def test_company_state_and_last_company() -> None:
    hidden = {"companies": {"old": {"include": False}}}
    suggestions, _ = check([{"kind": "company_show", "company_id": "old"}], overrides=hidden)
    assert suggestions[0].value == {"kind": "company", "company": "old", "include": True}
    suggestions, warnings = check(
        [{"kind": "company_hide", "company_id": "acme"}], overrides=hidden
    )
    assert suggestions == []
    assert "последнюю компанию" in warnings[0]["reason"]
    suggestions, _ = check([{"kind": "company_hide", "company_id": "old"}])
    assert suggestions[0].value["include"] is False
    # The state of earlier accepted hides counts: two hides cannot leave no companies.
    suggestions, warnings = check(
        [
            {"kind": "company_hide", "company_id": "old"},
            {"kind": "company_hide", "company_id": "acme"},
        ]
    )
    assert kinds(suggestions) == ["company_hide"]
    assert "последнюю компанию" in warnings[0]["reason"]


def test_position_id_and_text() -> None:
    suggestions, _ = check([{"kind": "position", "company_id": "acme", "position_id": "middle"}])
    assert suggestions[0].value["position"] == "middle"
    assert suggestions[0].after == "Python-разработчик"
    suggestions, _ = check([{"kind": "position", "company_id": "acme", "text": "Python-инженер"}])
    assert suggestions[0].target == "Сменить должность"
    assert suggestions[0].value == {"kind": "position", "company": "acme", "text": "Python-инженер"}
    suggestions, _warnings = check(
        [{"kind": "position", "company_id": "acme", "position_id": "unknown"}]
    )
    assert suggestions == []


def test_stack_add_and_remove() -> None:
    suggestions, warnings = check(
        [
            {
                "kind": "stack",
                "company_id": "acme",
                "skills_add": ["Go", "Неизвестное"],
                "skills_remove": ["Jira", "Kafka"],
            }
        ]
    )
    assert suggestions[0].value == {
        "kind": "stack",
        "company": "acme",
        "add": ["Go"],
        "remove": ["Jira"],
    }
    assert suggestions[0].after["skills"] == [
        "FastAPI",
        "PostgreSQL",
        "Redis",
        "Go",
    ]
    assert len(warnings) == 1


def test_stack_removing_a_skill_warns_about_hidden_achievements() -> None:
    suggestions, _ = check([{"kind": "stack", "company_id": "acme", "skills_remove": ["Redis"]}])
    assert "скроет достижения" in suggestions[0].note
    assert "Внедрил кэш" in suggestions[0].note


def test_stack_has_nothing_to_change() -> None:
    suggestions, warnings = check(
        [
            {
                "kind": "stack",
                "company_id": "acme",
                "skills_add": ["FastAPI"],
                "skills_remove": ["React"],
            }
        ]
    )
    assert suggestions == []
    assert "стек не меняется" in warnings[0]["reason"]


def test_achievement_text_and_wording() -> None:
    suggestions, _ = check(
        [
            {
                "kind": "achievement_text",
                "company_id": "acme",
                "achievement_id": "mid",
                "text": "Ускорил",
            },
            {
                "kind": "achievement_wording",
                "company_id": "acme",
                "achievement_id": "cache",
                "wording_id": "main",
            },
        ]
    )
    assert kinds(suggestions) == ["achievement_text"]
    suggestions, _ = check(
        [
            {
                "kind": "achievement_wording",
                "company_id": "acme",
                "achievement_id": "mid",
                "wording_id": "w-lead",
            }
        ]
    )
    assert suggestions[0].value["wording"] == "w-lead"
    assert suggestions[0].target == "Выбрать формулировку «lead»"


def test_achievement_conflict_text_and_wording() -> None:
    suggestions, warnings = check(
        [
            {
                "kind": "achievement_text",
                "company_id": "acme",
                "achievement_id": "mid",
                "text": "Свой",
            },
            {
                "kind": "achievement_wording",
                "company_id": "acme",
                "achievement_id": "mid",
                "wording_id": "w-lead",
            },
        ]
    )
    assert kinds(suggestions) == ["achievement_text"]
    assert "уже меняется" in warnings[0]["reason"]


def test_achievement_hidden_cannot_get_text() -> None:
    hidden = {"companies": {"acme": {"achievements": {"mid": {"include": False}}}}}
    suggestions, warnings = check(
        [
            {
                "kind": "achievement_text",
                "company_id": "acme",
                "achievement_id": "mid",
                "text": "Свой",
            }
        ],
        overrides=hidden,
    )
    assert suggestions == []
    assert "сначала предложите показать" in warnings[0]["reason"]
    suggestions, _ = check(
        [{"kind": "achievement_show", "company_id": "acme", "achievement_id": "mid"}],
        overrides=hidden,
    )
    assert suggestions[0].value["include"] is True


def test_achievement_text_with_show_in_same_reply() -> None:
    hidden = {"companies": {"acme": {"achievements": {"mid": {"include": False}}}}}
    text = {
        "kind": "achievement_text",
        "company_id": "acme",
        "achievement_id": "mid",
        "text": "Свой",
    }
    show = {"kind": "achievement_show", "company_id": "acme", "achievement_id": "mid"}
    for items in ([text, show], [show, text]):
        suggestions, warnings = check(items, overrides=hidden)
        assert kinds(suggestions) == [item["kind"] for item in items]
        assert warnings == []


def test_achievement_text_with_hide_in_same_reply_is_dropped() -> None:
    text = {
        "kind": "achievement_text",
        "company_id": "acme",
        "achievement_id": "mid",
        "text": "Свой",
    }
    hide = {"kind": "achievement_hide", "company_id": "acme", "achievement_id": "mid"}
    suggestions, warnings = check([text, hide])
    assert kinds(suggestions) == ["achievement_hide"]
    assert "сначала предложите показать" in warnings[0]["reason"]


def test_achievement_text_finds_a_unique_achievement_without_company() -> None:
    suggestions, warnings = check(
        [{"kind": "achievement_text", "achievement_id": "mid", "text": "Свой"}]
    )
    assert kinds(suggestions) == ["achievement_text"]
    assert suggestions[0].value["company"] == "acme"
    assert warnings == []


def test_achievement_order_counts_a_show_in_same_reply() -> None:
    hidden = {"companies": {"acme": {"achievements": {"cache": {"include": False}}}}}
    suggestions, warnings = check(
        [
            {"kind": "achievement_show", "company_id": "acme", "achievement_id": "cache"},
            {"kind": "achievement_order", "company_id": "acme", "order": ["cache", "mid"]},
        ],
        overrides=hidden,
    )
    assert kinds(suggestions) == ["achievement_show", "achievement_order"]
    assert warnings == []


def test_achievement_order_appends_missing_and_refuses_same() -> None:
    suggestions, _ = check(
        [{"kind": "achievement_order", "company_id": "acme", "order": ["cache"]}]
    )
    assert suggestions[0].value["order"] == ["cache", "mid"]
    assert suggestions[0].after == ["Внедрил кэш", "Переработал алгоритм"]
    suggestions, _warnings = check(
        [{"kind": "achievement_order", "company_id": "acme", "order": ["mid", "cache"]}]
    )
    assert suggestions == []


def test_achievement_order_needs_two_shown() -> None:
    hidden = {"companies": {"acme": {"achievements": {"cache": {"include": False}}}}}
    suggestions, warnings = check(
        [{"kind": "achievement_order", "company_id": "acme", "order": ["cache", "mid"]}],
        overrides=hidden,
    )
    assert suggestions == []
    assert "показано меньше двух" in warnings[0]["reason"]


def test_skill_hide_and_show() -> None:
    suggestions, _ = check([{"kind": "skill_hide", "name": "PostgreSQL"}])
    assert suggestions[0].value == {"kind": "skill", "skill": "PostgreSQL", "hide": True}
    suggestions, _ = check([{"kind": "skill_hide", "name": "Pytest"}])
    assert suggestions == []
    suggestions, _ = check([{"kind": "skill_show", "name": "Pytest"}])
    assert suggestions[0].value["hide"] is False
    suggestions, _warnings = check([{"kind": "skill_hide", "name": "Kafka"}])
    assert suggestions == []


def test_skill_show_uses_the_same_hidden_state_as_the_input() -> None:
    # A skill without a mention is hidden in «Навыки» by default (018 §3.6): showing it changes
    # the state, unlike a stack skill outside the groups.
    suggestions, _ = check([{"kind": "skill_show", "name": "Go"}])
    assert suggestions[0].value == {"kind": "skill", "skill": "Go", "hide": False}
    outside = {"skill_categories": {"tools": {"skills": {"Jira": False}}}}
    suggestions, warnings = check([{"kind": "skill_show", "name": "Jira"}], overrides=outside)
    assert suggestions == []
    assert "не меняется" in warnings[0]["reason"]
    excluded = {"skills": {"FastAPI": {"exclude": True}}}
    suggestions, warnings = check([{"kind": "skill_show", "name": "FastAPI"}], overrides=excluded)
    assert suggestions == []
    assert "исключён" in warnings[0]["reason"]


def test_skill_order() -> None:
    suggestions, _ = check(
        [{"kind": "skill_order", "category_id": "backend", "order": ["redis", "FastAPI"]}]
    )
    assert suggestions[0].value["order"] == ["Redis", "FastAPI", "PostgreSQL"]
    assert suggestions[0].before == ["FastAPI", "PostgreSQL", "Redis"]


def test_group_name_hide_and_skills() -> None:
    suggestions, _ = check([{"kind": "group_name", "category_id": "tools", "text": "Прочее"}])
    assert suggestions[0].value == {"kind": "group_name", "group": "tools", "name": "Прочее"}
    suggestions, _ = check([{"kind": "group_name", "category_id": "tools", "text": "Бэкенд"}])
    assert suggestions == []
    suggestions, _ = check([{"kind": "group_hide", "category_id": "tools"}])
    assert suggestions[0].value["include"] is False
    suggestions, _warnings = check(
        [{"kind": "group_hide", "category_id": "tools"}],
        overrides={"skill_categories": {"backend": {"include": False}}},
    )
    assert suggestions == []
    suggestions, _ = check(
        [
            {
                "kind": "group_skills",
                "category_id": "tools",
                "skills_add": ["Go"],
                "skills_remove": ["Jira"],
            }
        ]
    )
    assert suggestions[0].value["add"] == ["Go"]
    assert suggestions[0].after["skills"] == ["Go"]


def test_group_new_and_delete() -> None:
    suggestions, _ = check(
        [
            {
                "kind": "group_new",
                "name": "Данные",
                "skills": ["FastAPI", "PostgreSQL"],
                "after": "backend",
            }
        ]
    )
    assert suggestions[0].value["group"] == "own-7-1"
    assert suggestions[0].after == {
        "name": "Данные",
        "skills": ["FastAPI", "PostgreSQL"],
        "after": "backend",
    }
    suggestions, _ = check([{"kind": "group_new", "name": "Данные", "skills": []}])
    assert suggestions == []
    suggestions, _ = check([{"kind": "group_delete", "category_id": "tools"}])
    assert suggestions[0].value == {"kind": "group_delete", "group": "tools", "own": False}
    own = {"skill_categories": {"own": {"name": {"ru": "Своё"}, "skills": {"Redis": True}}}}
    suggestions, _ = check([{"kind": "group_delete", "category_id": "own"}], overrides=own)
    assert suggestions[0].value["own"] is True
    suggestions, _warnings = check(
        [{"kind": "group_delete", "category_id": "backend"}],
        overrides={"skill_categories": {"tools": {"include": False}}},
    )
    assert suggestions == []


def test_limit_twelve() -> None:
    items = [
        {"kind": "title", "text": "Роль"},
        {"kind": "about", "text": "Другой текст"},
        {"kind": "company_hide", "company_id": "old"},
        {"kind": "position", "company_id": "acme", "position_id": "middle"},
        {"kind": "stack", "company_id": "acme", "skills_remove": ["Jira"]},
        {"kind": "achievement_text", "company_id": "acme", "achievement_id": "mid", "text": "Свой"},
        {"kind": "achievement_hide", "company_id": "acme", "achievement_id": "cache"},
        {"kind": "achievement_order", "company_id": "acme", "order": ["cache", "mid"]},
        {"kind": "skill_hide", "name": "FastAPI"},
        {"kind": "skill_hide", "name": "PostgreSQL"},
        {"kind": "skill_order", "category_id": "backend", "order": ["Redis", "FastAPI"]},
        {"kind": "group_name", "category_id": "tools", "text": "Прочее"},
        {"kind": "group_hide", "category_id": "tools"},
        {"kind": "group_skills", "category_id": "backend", "skills_add": ["Go"]},
    ]
    suggestions, warnings = check(items)
    assert len(suggestions) == 12
    assert any("больше 12" in w["reason"] for w in warnings)

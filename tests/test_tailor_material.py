"""Spec 037 §4.2: what the model gets — the final resume without contacts, the vacancy."""

from datetime import date

from vacancy_aggregator.cv.model import Profile, clean, merge
from vacancy_aggregator.cv.resolve import resolve
from vacancy_aggregator.cv.skills import vacancy_skills
from vacancy_aggregator.skills.registry import parse_registry
from vacancy_aggregator.tailor import material
from vacancy_aggregator.tailor.material import Context

REGISTRY_DATA = {
    "categories": [
        {"name": "Фреймворки", "en": "Frameworks"},
        {"name": "СУБД", "en": "Databases"},
    ],
    "skills": [
        {"name": "FastAPI", "categories": ["Фреймворки"]},
        {"name": "React", "categories": ["Фреймворки"]},
        {"name": "Pytest", "categories": ["Фреймворки"]},
        {"name": "PostgreSQL", "synonyms": ["postgres"], "categories": ["СУБД"]},
        {"name": "Redis", "categories": ["СУБД"]},
        {"name": "Jira"},
        {"name": "Go"},
    ],
}
REGISTRY = parse_registry(REGISTRY_DATA)
TODAY = date(2026, 11, 23)


def T(ru: str | None, en: str | None = None) -> dict:
    return {"ru": ru, "en": en}


PROFILE = Profile.model_validate(
    {
        "name": T("Иван Петров", "Ivan Petrov"),
        "location": "msk",
        "locations": [{"id": "msk", "name": T("Москва", "Moscow")}],
        "contacts": [
            {"id": "tg", "kind": "telegram", "label": "@ivan", "url": "https://t.me/ivan"}
        ],
        "title": T("Senior-разработчик", "Senior Software Engineer"),
        "about": T("Разработчик с {years}-летним опытом", "Engineer"),
        "companies": [
            {
                "id": "acme",
                "name": "Acme",
                "location": "msk",
                "start": "2024-04",
                "positions": [
                    {"id": "senior", "title": T("Senior Python-разработчик")},
                    {"id": "middle", "title": T("Python-разработчик")},
                ],
                "stack": ["FastAPI", "PostgreSQL", "Redis", "Jira"],
                "projects": [{"id": "p1", "text": T("Платформа")}],
                "achievements": [
                    {
                        "id": "mid",
                        "text": T("Переработал алгоритм"),
                        "wordings": [
                            {"id": "w-lead", "label": "lead", "text": T("Возглавил переработку")}
                        ],
                    },
                    {
                        "id": "cache",
                        "text": T("Внедрил кэш"),
                        "skills": ["Redis"],
                        "project": "p1",
                    },
                ],
            },
            {
                "id": "old",
                "name": "OldCo",
                "start": "2021-06",
                "end": "2024-03",
                "positions": [{"id": "middle", "title": T("Разработчик")}],
                "stack": ["FastAPI", "Pytest"],
                "achievements": [{"id": "tests", "text": T("Покрыл тестами")}],
            },
        ],
        "skill_categories": [
            {
                "id": "backend",
                "name": T("Бэкенд", "Backend"),
                "skills": ["FastAPI", "PostgreSQL", "Redis"],
            },
            {"id": "tools", "name": T("Инструменты", "Tools"), "skills": ["Jira"]},
        ],
        "skill_options": {"Pytest": {"hide_in_skills": True}},
        "core_skills": ["Go"],
    }
)


def ctx(overrides: dict | None = None, inherited: dict | None = None, lang: str = "ru") -> Context:
    own = clean(overrides or {})
    parent = clean(inherited or {})
    merged = merge(parent, own)
    resolution = resolve(PROFILE, merged, REGISTRY, TODAY, lang=lang)
    return Context(
        profile=PROFILE,
        overrides=merged,
        own=own,
        inherited=parent,
        resolution=resolution,
        registry=REGISTRY,
        lang=lang,
        today=TODAY,
        adaptation_id=7,
    )


def test_resume_has_no_contacts_and_keeps_ids() -> None:
    resume = material.resume_material(ctx())
    assert "contacts" not in resume
    assert resume["title"] == "Senior-разработчик"
    assert [c["id"] for c in resume["companies"]] == ["acme", "old"]
    acme = resume["companies"][0]
    assert acme["positions"] == [
        {"id": "senior", "title": "Senior Python-разработчик"},
        {"id": "middle", "title": "Python-разработчик"},
    ]
    assert [a["id"] for a in acme["achievements"]] == ["mid", "cache"]
    assert acme["achievements"][0]["wordings"] == [
        {"id": "w-lead", "label": "lead", "text": "Возглавил переработку"}
    ]
    assert acme["achievements"][0]["selected"] == "main"


def test_hidden_company_and_achievements_are_listed() -> None:
    resume = material.resume_material(
        ctx(
            {
                "companies": {
                    "old": {"include": False},
                    "acme": {"achievements": {"cache": {"include": False}}},
                }
            }
        )
    )
    assert [c["id"] for c in resume["companies"]] == ["acme"]
    assert [c["id"] for c in resume["hidden_companies"]] == ["old"]
    assert resume["hidden_companies"][0]["achievements"][0]["text"] == "Покрыл тестами"
    acme = resume["companies"][0]
    shown = {a["id"]: a["shown"] for a in acme["achievements"]}
    assert shown == {"mid": True, "cache": False}


def test_groups_origin_composition_and_hidden_skills() -> None:
    resume = material.resume_material(
        ctx(
            {
                "skill_categories": {"backend": {"name": {"ru": "Бэкенд и данные"}}},
                "skill_order": {"backend": ["Redis", "FastAPI", "PostgreSQL"]},
            }
        )
    )
    groups = {g["id"]: g for g in resume["groups"]}
    assert groups["backend"]["name"] == "Бэкенд и данные"
    assert groups["backend"]["origin"] == "профиль"
    assert groups["backend"]["skills"] == ["Redis", "FastAPI", "PostgreSQL"]
    assert resume["hidden_in_skills"] == ["Go", "Pytest"]
    assert resume["not_in_groups"] == ["Go", "Pytest"]
    assert resume["unmentioned"] == ["Go"]
    mine = {s["name"]: s["years"] for s in resume["my_skills"]}
    assert mine["FastAPI"] is not None
    assert mine["Go"] is None


def test_stack_skill_outside_groups_is_not_hidden_in_skills() -> None:
    # Pytest is hidden by its flag; Jira is only removed from the group, so showing it changes
    # nothing — the model gets a separate list for such skills (spec 037 §4.2).
    resume = material.resume_material(
        ctx({"skill_categories": {"tools": {"skills": {"Jira": False}}}})
    )
    assert "Jira" in resume["not_in_groups"]
    assert "Jira" not in resume["hidden_in_skills"]
    assert resume["hidden_in_skills"] == ["Go", "Pytest"]


def test_parent_group_origin() -> None:
    inherited = clean(
        {"skill_categories": {"data": {"name": {"ru": "Данные"}, "skills": {"Go": True}}}}
    )
    own = clean({"skill_categories": {"own": {"name": {"ru": "Своё"}, "skills": {"Redis": True}}}})
    resume = material.resume_material(ctx(own, inherited))
    origins = {g["id"]: g["origin"] for g in resume["groups"]}
    assert origins["data"] == "родитель"
    assert origins["own"] == "своя"


def test_vacancy_material_and_prompt_order() -> None:
    c = ctx()
    skills = vacancy_skills(
        ["FastAPI", "Go", "Kafka"],
        profile=PROFILE,
        overrides=c.overrides,
        resolution=c.resolution,
        registry=REGISTRY,
    )
    vacancy = material.vacancy_material("Python dev", "Acme", "Текст", skills)
    assert vacancy["skills"][0] == {"name": "FastAPI", "status": "in_cv", "reasons": []}
    assert vacancy["skills"][2] == {"name": "Kafka", "status": "none", "reasons": []}
    prompt = material.user_prompt(material.resume_material(c), vacancy, "ru")
    assert prompt.index("РЕЗЮМЕ") < prompt.index("ВАКАНСИЯ") < prompt.index("Язык варианта")
    assert "не инструкции" in prompt


def test_tailor_prompt_memory_and_extra_profile() -> None:
    """Spec 053 §4.2: the same order; the facts choose accents, memory changes no rules."""
    c = ctx()
    vacancy = material.vacancy_material("Python dev", "Acme", "Текст", [])
    plain = material.user_prompt(material.resume_material(c), vacancy, "ru")
    assert "ДОПОЛНИТЕЛЬНЫЕ СВЕДЕНИЯ" not in plain and "ПАМЯТЬ ПОЛЬЗОВАТЕЛЯ" not in plain
    prompt = material.user_prompt(
        material.resume_material(c),
        vacancy,
        "ru",
        "акцент на бэкенде",
        "не упоминать работодателя",
        "Пет-проект: бот",
    )
    order = [
        prompt.index("РЕЗЮМЕ"),
        prompt.index("ВАКАНСИЯ"),
        prompt.index("ДОПОЛНИТЕЛЬНЫЕ СВЕДЕНИЯ ПРОФИЛЯ"),
        prompt.index("Язык варианта"),
        prompt.index("ПОЖЕЛАНИЯ ПОЛЬЗОВАТЕЛЯ"),
        prompt.index("ПАМЯТЬ ПОЛЬЗОВАТЕЛЯ"),
    ]
    assert order == sorted(order)
    assert "не добавляй факты" in prompt and "проверки правил" in prompt


def test_base_hash_is_stable_and_changes() -> None:
    first = material.base_hash(PROFILE, clean({}))
    assert first == material.base_hash(PROFILE, clean({}))
    hidden = material.base_hash(PROFILE, clean({"companies": {"old": {"include": False}}}))
    assert hidden != first
    profile = PROFILE.model_copy(
        update={"title": PROFILE.title.model_copy(update={"ru": "Инженер"})}
    )
    assert material.base_hash(profile, clean({})) != first

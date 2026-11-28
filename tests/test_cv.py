"""Resumes: overrides, resolving, skills (spec 009). A synthetic profile, no personal data."""

from datetime import date

import pytest
from pydantic import ValidationError

from vacancy_aggregator.cv.legacy import registry_categories, upgrade_profile
from vacancy_aggregator.cv.model import Contact, Profile, SkillOptions, Text, clean, merge
from vacancy_aggregator.cv.refs import rename_in_overrides, rename_in_profile
from vacancy_aggregator.cv.resolve import filename, resolve, years_of_experience
from vacancy_aggregator.cv.skills import my_skills, vacancy_skills
from vacancy_aggregator.skills.registry import parse_registry

TODAY = date(2026, 10, 30)

# Categories as the registry held them before spec 018: the profile gets them by `upgrade_profile`.
REGISTRY_DATA = {
    "categories": [
        {"name": "Фреймворки", "en": "Frameworks"},
        {"name": "СУБД", "en": "Databases"},
        {"name": "Брокеры", "en": "Brokers"},
    ],
    "skills": [
        {"name": "FastAPI", "categories": ["Фреймворки"]},
        {"name": "React", "categories": ["Фреймворки"]},
        {"name": "Pytest", "categories": ["Фреймворки"]},
        {"name": "aiohttp", "categories": ["Фреймворки"]},
        {"name": "PostgreSQL", "synonyms": ["postgres"], "categories": ["СУБД"]},
        {"name": "Redis", "categories": ["СУБД", "Брокеры"]},
        {"name": "Kafka", "categories": ["Брокеры"]},
        {"name": "Jira"},
        {"name": "Go"},
        {"name": "Английский язык", "not_skill": True},
    ],
}
REGISTRY = parse_registry(REGISTRY_DATA)


def T(ru: str | None, en: str | None = None) -> dict:
    return {"ru": ru, "en": en}


PROFILE = Profile.model_validate(
    upgrade_profile(
        {
            "name": T("Иван Петров", "Ivan Petrov"),
            "location": "msk",
            "locations": [
                {"id": "msk", "name": T("Москва", "Moscow")},
                {"id": "rem", "name": T("Удалённо", "Remote")},
            ],
            "contacts": [
                {"id": "tg", "kind": "telegram", "label": "@ivan", "url": "https://t.me/ivan"}
            ],
            "title": T("Senior-разработчик", "Senior Software Engineer"),
            "about": T("Разработчик с {years}-летним опытом, {{x}}", "Engineer, {years} years"),
            "companies": [
                {
                    "id": "acme",
                    "name": "Acme",
                    "location": "rem",
                    "start": "2024-04",
                    "end": None,
                    "positions": [
                        {
                            "id": "senior",
                            "title": T("Senior Python-разработчик", "Senior Python Engineer"),
                        },
                        {"id": "lead", "title": T("Ведущий разработчик", "Lead Engineer")},
                        {"id": "middle", "title": T("Python-разработчик", "Python Engineer")},
                    ],
                    "stack": ["FastAPI", "React", "PostgreSQL", "Redis", "Jira"],
                    "projects": [{"id": "p1", "text": T("Платформа", "Platform")}],
                    "achievements": [
                        {
                            "id": "lead",
                            "text": T("Возглавил переработку", "Led a rewrite"),
                            "off_by_default": True,
                        },
                        {
                            "id": "mid",
                            "text": T("Переработал алгоритм", "Rewrote"),
                            "wordings": [
                                {
                                    "id": "w-lead",
                                    "label": "lead",
                                    "text": T("Возглавил переработку алгоритма", None),
                                }
                            ],
                        },
                        {
                            "id": "ui",
                            "text": T("Ускорил таблицу", "Faster grid"),
                            "skills": ["React"],
                            "project": "p1",
                        },
                        {"id": "cache", "text": T("Внедрил кэш", None), "skills": ["Redis"]},
                    ],
                },
                {
                    "id": "old",
                    "name": "OldCo",
                    "location": "msk",
                    "start": "2021-06",
                    "end": "2024-03",
                    "positions": [{"id": "middle", "title": T("Разработчик", "Software Engineer")}],
                    "stack": ["FastAPI", "Pytest", "Kafka", "PostgreSQL"],
                    "achievements": [{"id": "tests", "text": T("Покрыл тестами", "Tests")}],
                },
            ],
            "education": [
                {"id": "uni", "name": T("Университет", "University"), "end": 2022, "start": 2018}
            ],
            "languages": [{"id": "en", "name": T("Английский", "English"), "level": T("B1", "B1")}],
            "hidden_skills": ["Pytest"],
            "skill_order": ["PostgreSQL", "Redis", "FastAPI"],
        },
        registry_categories(REGISTRY_DATA),
    )
)


def run(overrides: dict):
    return resolve(PROFILE, clean(overrides), REGISTRY, TODAY)


def achievements(res, company: str = "acme") -> list[str]:
    return [a.id for c in res.cv.companies if c.id == company for a in c.achievements]


def test_company_english_name() -> None:
    """The English name in an English resume; the Russian one when it is not set (033 §3)."""
    company = {
        "id": "acme",
        "name": "Акме",
        "name_en": "Acme",
        "start": "2024-01",
        "positions": [{"id": "p", "title": T("Разработчик", "Engineer")}],
        "achievements": [{"id": "a", "text": T("Сделал", "Did")}],
    }
    profile = Profile.model_validate(
        {
            "name": T("Иван", "Ivan"),
            "companies": [
                company,
                {
                    **company,
                    "id": "no-en",
                    "name": "Без EN",
                    "name_en": None,
                    "positions": [{"id": "p2", "title": T("Разработчик", "Engineer")}],
                    "achievements": [{"id": "a2", "text": T("Сделал", "Did")}],
                },
            ],
        }
    )
    ru = resolve(profile, {}, REGISTRY, TODAY)
    en = resolve(profile, {"lang": "en"}, REGISTRY, TODAY)
    assert [c.name for c in ru.cv.companies] == ["Акме", "Без EN"]
    # Without `name_en` the English resume shows the Russian name (the second company).
    assert [c.name for c in en.cv.companies] == ["Acme", "Без EN"]


def test_lang_override() -> None:
    """`lang` builds the resume in another language (spec 033 §4, §5)."""
    assert run({"lang": "ru"}).cv.lang == "ru"
    assert resolve(PROFILE, clean({"lang": "ru"}), REGISTRY, TODAY, lang="en").cv.lang == "en"


def test_merge_chain_and_clean() -> None:
    parent = clean(
        {
            "lang": "en",
            "about": T("о себе", "about"),
            "skills": {"React": {"hide_in_skills": True, "alias": "R"}},
        }
    )
    child = clean(
        {"about": {"en": "mine"}, "skills": {"React": {"hide_in_skills": False, "alias": None}}}
    )
    merged = merge(parent, child)
    assert merged["lang"] == "en"
    assert merged["about"] == {"ru": "о себе", "en": "mine"}
    assert merged["skills"] == {"React": {"hide_in_skills": False, "alias": "R"}}
    # Overrides before spec 018: excluded → all three flags; hidden → «Навыки» only.
    assert clean(
        {"excluded_skills": {"React": True, "Jira": False}, "hidden_skills": {"Go": True}}
    ) == {
        "skills": {
            "React": {"exclude": True},
            "Jira": {"exclude": False},
            "Go": {"hide_in_skills": True},
        }
    }
    # Skills without experience (gone with 018 §3.7) → core skills shown in «Навыки».
    assert clean(
        {
            "extra_skills": {"Go": True, "Rust": False, "SDD": True},
            "core_skills": {"go": False},
            "skills": {"SDD": {"hide_in_skills": True}},
        }
    ) == {
        "core_skills": {"go": True, "SDD": True},
        "skills": {"Go": {"hide_in_skills": False}, "SDD": {"hide_in_skills": True}},
    }
    assert clean({"extra_skills": {"Go": False}}) == {}
    assert clean({"companies": {"acme": {"include": None}}, "title": None}) == {}
    with pytest.raises(ValidationError):
        clean({"unknown": 1})


def test_position_choice() -> None:
    """The company's first position, a chosen one or an own text (spec 031 §4.2)."""
    res = run({"lang": "ru"})
    assert res.cv.companies[0].position == "Senior Python-разработчик"
    assert res.choices["companies.acme.position"] == "senior"
    middle = run({"lang": "ru", "companies": {"acme": {"position": "middle"}}})
    assert middle.cv.companies[0].position == "Python-разработчик"
    own = run({"lang": "ru", "companies": {"acme": {"position_text": T("Тимлид")}}})
    assert own.cv.companies[0].position == "Тимлид"
    assert own.choices["companies.acme.position"] == "own"
    gone = run({"companies": {"acme": {"position": "cto"}}})
    assert gone.cv.companies[0].position == "Senior Python-разработчик"
    assert [i.ref for i in gone.errors] == ["orphan:companies.acme.position"]
    with pytest.raises(ValidationError):  # one choice in one layer
        clean({"companies": {"acme": {"position": "lead", "position_text": T("x")}}})
    profile = PROFILE.model_copy(deep=True)
    profile.companies[1].positions = []
    res = resolve(profile, {}, REGISTRY, TODAY)
    assert any(i.message == "у компании нет должности" for i in res.errors)


def test_wordings() -> None:
    """The main wording, a chosen one, an own text; the nearest choice wins (spec 031 §4.3)."""
    res = run({"lang": "ru"})
    acme = res.cv.companies[0]
    assert "lead" not in achievements(res)  # off by default
    assert next(a.text for a in acme.achievements if a.id == "mid") == "Переработал алгоритм"
    assert res.choices["companies.acme.achievements.mid"] == "main"
    lead = {"companies": {"acme": {"achievements": {"mid": {"wording": "w-lead"}}}}}
    res = run({"lang": "ru", **lead})
    text = next(a.text for a in res.cv.companies[0].achievements if a.id == "mid")
    assert text == "Возглавил переработку алгоритма"
    assert res.choices["companies.acme.achievements.mid"] == "w-lead"
    errors = run({"lang": "en", **lead}).errors
    assert "companies.acme.achievements.mid" in [i.ref for i in errors]
    # A child goes back to the main wording; an own text over a parent's wording and back.
    main = {"companies": {"acme": {"achievements": {"mid": {"wording": "main"}}}}}
    own = {"companies": {"acme": {"achievements": {"mid": {"text": T("Своё")}}}}}
    assert merge(lead, main)["companies"]["acme"]["achievements"]["mid"] == {"wording": "main"}
    assert merge(lead, own)["companies"]["acme"]["achievements"]["mid"] == {"text": T("Своё")}
    assert merge(own, lead)["companies"]["acme"]["achievements"]["mid"] == {"wording": "w-lead"}
    res = run(
        {
            "lang": "ru",
            **merge(own, {"companies": {"acme": {"achievements": {"mid": {"include": True}}}}}),
        }
    )
    assert next(a.text for a in res.cv.companies[0].achievements if a.id == "mid") == "Своё"
    gone = run({"companies": {"acme": {"achievements": {"mid": {"wording": "w-x"}}}}})
    assert [i.ref for i in gone.errors] == ["orphan:companies.acme.achievements.mid.wording"]
    with pytest.raises(ValidationError):
        clean(
            {
                "companies": {
                    "acme": {"achievements": {"mid": {"wording": "w-lead", "text": T("x")}}}
                }
            }
        )
    with pytest.raises(ValidationError):  # `main` is the main wording's
        Profile.model_validate(
            {
                "companies": [
                    {
                        "id": "c",
                        "name": "C",
                        "start": "2020-01",
                        "achievements": [
                            {
                                "id": "a",
                                "text": T("x"),
                                "wordings": [{"id": "main", "text": T("y")}],
                            }
                        ],
                    }
                ]
            }
        )


def test_excluded_and_hidden_skills() -> None:
    res = run({"excluded_skills": {"React": True}})
    acme = res.cv.companies[0]
    assert "React" not in acme.stack
    assert "ui" not in achievements(res)  # its only technology is excluded
    assert res.elements["companies.acme.achievements.ui"].auto is False
    skills = {g.category: g.skills for g in res.cv.skills}
    assert "React" not in skills["Фреймворки"]
    assert "Pytest" not in skills["Фреймворки"]  # hidden in «Навыки»…
    assert "Pytest" in res.cv.companies[1].stack  # …but stays in the stack
    assert "Jira" in acme.stack and all("Jira" not in g.skills for g in res.cv.skills)
    # Order: the profile's order, then alphabetical; Redis is in two categories.
    assert skills == {
        "Фреймворки": ["FastAPI"],
        "СУБД": ["PostgreSQL", "Redis"],
        "Брокеры": ["Redis", "Kafka"],
    }
    unhidden = run({"hidden_skills": {"Pytest": False}, "skill_order": {"Фреймворки": ["Pytest"]}})
    assert unhidden.cv.skills[0].skills == ["Pytest", "FastAPI", "React"]


def test_stack_changes_and_validation() -> None:
    res = run({"companies": {"old": {"stack": {"aiohttp": True, "Kafka": False, "fastapi": True}}}})
    assert res.cv.companies[1].stack == ["FastAPI", "Pytest", "PostgreSQL", "aiohttp"]
    assert "Kafka" not in {s for g in res.cv.skills for s in g.skills}
    # A manually included achievement with a technology outside the stack is an error.
    res = run(
        {
            "companies": {
                "acme": {"stack": {"Redis": False}, "achievements": {"cache": {"include": True}}}
            }
        }
    )
    assert [i.message for i in res.errors] == ["технология «Redis» не в стеке компании"]
    assert res.errors[0].ref == "companies.acme.achievements.cache"


def test_text_overrides_and_translations() -> None:
    en = run({"lang": "en"})
    assert en.cv.about == "Engineer, 5 years"  # 2021-06 .. today
    assert [i.ref for i in en.errors] == ["companies.acme.achievements.cache"]  # no English
    fixed = run(
        {
            "lang": "en",
            "companies": {"acme": {"achievements": {"cache": {"text": T(None, "Cache")}}}},
        }
    )
    assert fixed.errors == [] and "Cache" in [a.text for a in fixed.cv.companies[0].achievements]
    assert run({}).cv.about == "Разработчик с 5-летним опытом, {x}"
    assert run({"companies": {"acme": {"show_projects": False}}}).cv.companies[0].projects == []
    assert run({}).cv.companies[0].projects[0].text == "Платформа"
    assert run({}).cv.companies[0].dates == "2024.04 – н.в."
    assert run({"layout": {"date_format": "month"}, "lang": "en"}).cv.companies[1].dates == (
        "June 2021 – March 2024"
    )


def test_shown_core_skills_and_orphans() -> None:
    """A core skill out of the stacks is hidden in «Навыки» by default; «скрыть в навыках» off
    shows it in its category (spec 018 §3.6)."""
    profile = PROFILE.model_copy(deep=True)
    profile.core_skills = ["Go", "Rust", "FastAPI"]
    next(c for c in profile.skill_categories if c.id == "Фреймворки").skills.append("Go")
    res = resolve(profile, {}, REGISTRY, TODAY)
    assert "Go" not in _skills(res)["Фреймворки"]
    shown = {"skills": {"Go": {"hide_in_skills": False}, "Rust": {"hide_in_skills": False}}}
    res = resolve(profile, clean(shown), REGISTRY, TODAY)
    assert _skills(res)["Фреймворки"][-1] == "Go"
    assert not any("без опыта" in i.message for i in res.issues)
    assert any(i.message == "у навыка «Rust» нет категории" for i in res.issues)
    # The profile shows it for every variant; a variant hides it back.
    profile.skill_options["Go"] = SkillOptions(hide_in_skills=False)
    assert "Go" in _skills(resolve(profile, {}, REGISTRY, TODAY))["Фреймворки"]
    hidden = clean({"skills": {"Go": {"hide_in_skills": True}}})
    assert "Go" not in _skills(resolve(profile, hidden, REGISTRY, TODAY))["Фреймворки"]
    res = run(
        {
            "companies": {
                "gone": {"include": False},
                "acme": {"achievements": {"x": {"include": True}}},
            }
        }
    )
    assert {i.ref for i in res.errors} == {
        "orphan:companies.gone",
        "orphan:companies.acme.achievements.x",
    }


def test_inclusion_and_order() -> None:
    res = run(
        {
            "company_order": ["old"],
            "companies": {
                "acme": {"achievement_order": ["cache"], "achievements": {"ui": {"include": False}}}
            },
            "languages": {"en": {"level": T("B2", "B2")}},
            "education": {"uni": {"include": False}},
        }
    )
    assert [c.id for c in res.cv.companies] == ["old", "acme"]
    assert achievements(res) == ["cache", "mid"]
    assert res.elements["companies.acme.achievements.ui"].model_dump() == {
        "included": False,
        "auto": True,
    }
    assert res.cv.languages[0].level == "B2" and res.cv.education == []
    assert run({"companies": {"acme": {"include": False}}}).cv.companies[0].id == "old"


def test_years_and_my_skills() -> None:
    assert years_of_experience(PROFILE.companies, TODAY) == 5
    skills = {s.name: s for s in my_skills(PROFILE, TODAY)}
    # 2021-06..2024-03 (34 months) + 2024-04..2026-10 (31 months), no overlap.
    assert skills["FastAPI"].months == 65 and skills["FastAPI"].years == 5.4
    assert skills["Kafka"].months == 34 and skills["Pytest"].hidden
    overlapping = PROFILE.model_copy(deep=True)
    overlapping.companies[1].end = "2025-03"  # overlaps Acme by a year
    assert {s.name: s.months for s in my_skills(overlapping, TODAY)}["FastAPI"] == 65


def test_vacancy_skills() -> None:
    overrides = clean({"excluded_skills": {"React": True}, "core_skills": {"Go": True}})
    res = resolve(PROFILE, overrides, REGISTRY, TODAY)
    out = vacancy_skills(
        ["postgres", "React", "Pytest", "Go", "Rust", "Английский язык", "PostgreSQL"],
        profile=PROFILE,
        overrides=overrides,
        resolution=res,
        registry=REGISTRY,
    )
    assert [(s.name, s.status, s.reasons) for s in out] == [
        ("PostgreSQL", "in_cv", []),
        ("React", "hidden", ["excluded"]),
        ("Pytest", "hidden", ["hidden"]),
        ("Go", "core", []),
        ("Rust", "none", []),
    ]
    without_old = clean({"companies": {"old": {"include": False}}})
    res = resolve(PROFILE, without_old, REGISTRY, TODAY)
    out = vacancy_skills(
        ["Kafka"], profile=PROFILE, overrides=without_old, resolution=res, registry=REGISTRY
    )
    assert out[0].status == "in_profile"


def test_rename_skill() -> None:
    doc = PROFILE.model_dump()
    renamed = rename_in_profile(doc, "redis", "Redis Cluster")
    acme = renamed["companies"][0]
    assert "Redis Cluster" in acme["stack"] and acme["achievements"][3]["skills"] == [
        "Redis Cluster"
    ]
    categories = {c["id"]: c["skills"] for c in renamed["skill_categories"]}
    assert categories["СУБД"] == ["PostgreSQL", "Redis Cluster"]
    options = rename_in_profile({"skill_options": {"redis": {"alias": "R"}}}, "Redis", "KeyDB")
    assert options == {"skill_options": {"KeyDB": {"alias": "R"}}}
    overrides = {
        "companies": {"acme": {"stack": {"Redis": False}, "stack_order": ["Redis", "Kafka"]}},
        "skills": {"Redis": {"hide_in_skills": True}},
    }
    assert rename_in_overrides(overrides, "Redis", "R") == {
        "companies": {"acme": {"stack": {"R": False}, "stack_order": ["R", "Kafka"]}},
        "skills": {"R": {"hide_in_skills": True}},
    }


def test_wording_skills() -> None:
    """The shown wording's skills hide the achievement and are checked (spec 031 §3.3)."""
    profile = PROFILE.model_copy(deep=True)
    mid = profile.companies[0].achievements[1]
    mid.wordings[0].skills = ["React"]
    lead = {"companies": {"acme": {"achievements": {"mid": {"wording": "w-lead"}}}}}
    react_off = {"skills": {"React": {"exclude": True}}}
    res = resolve(profile, clean(react_off), REGISTRY, TODAY)
    assert "mid" in achievements(res)  # the main wording has no skills
    res = resolve(profile, clean(merge(react_off, lead)), REGISTRY, TODAY)
    assert (
        "mid" not in achievements(res)
        and res.elements["companies.acme.achievements.mid"].auto is False
    )
    mid.wordings[0].skills = ["Go"]  # not in the stack
    res = resolve(profile, clean({**lead, "lang": "ru"}), REGISTRY, TODAY)
    assert any("«Go» не в стеке" in i.message for i in res.errors)
    assert not any("«Go»" in i.message for i in resolve(profile, {}, REGISTRY, TODAY).errors)
    assert mid.all_skills() == ["Go"]


def test_filename() -> None:
    assert filename(
        "{name}_{title}", name="Ivan Petrov", title="Senior Python Engineer", lang="en"
    ) == ("Ivan_Petrov_Senior_Python_Engineer.pdf")
    assert filename(
        "{name} {title}", name="Иван", title="Senior Python-разработчик", lang="ru"
    ) == ("Ivan_Senior_Python-razrabotchik.pdf")
    # The default: `{name}_{title}` (spec 031 §4.4).
    assert run({"lang": "en"}).cv.layout.filename == "Ivan_Petrov_Senior_Software_Engineer.pdf"


def test_years() -> None:
    res = run({"about": T("{grade} с {years} годами")})
    assert res.cv.about == "{grade} с 5 годами"  # `{grade}` is gone (spec 031 §3.1)
    # A company taken out of the variant doesn't count (2021-06..2024-03 is left).
    res = run({"about": T("{years}"), "companies": {"acme": {"include": False}}})
    assert res.cv.about == "2"


def test_achievement_projects() -> None:
    res = run({})
    acme = res.cv.companies[0]
    assert [(g.project.id, [a.id for a in g.achievements]) for g in acme.groups] == [("p1", ["ui"])]
    assert [a.id for a in acme.ungrouped] == ["mid", "cache"]
    # An excluded project hides its achievements; a manual include wins (spec 010 §5).
    off = run({"companies": {"acme": {"projects": {"p1": {"include": False}}}}})
    assert "ui" not in achievements(off) and off.cv.companies[0].groups == []
    assert off.elements["companies.acme.achievements.ui"].auto is False
    forced = run(
        {
            "companies": {
                "acme": {
                    "projects": {"p1": {"include": False}},
                    "achievements": {"ui": {"include": True}},
                }
            }
        }
    )
    assert "ui" in achievements(forced) and "ui" in [a.id for a in forced.cv.companies[0].ungrouped]
    # Hiding a company's projects does not hide its achievements.
    assert "ui" in achievements(run({"companies": {"acme": {"show_projects": False}}}))
    assert run({"companies": {"acme": {"show_projects": False}}}).cv.companies[0].projects == []


def test_show_projects_legacy_top_level() -> None:
    """The legacy top-level `show_projects` reads as «hidden in every company» (spec 010 §5): the
    start step moves it onto companies, the resolver does the same for un-migrated documents."""
    legacy = resolve(PROFILE, {"show_projects": False}, REGISTRY, TODAY)
    assert legacy.cv.companies[0].projects == []
    assert resolve(PROFILE, {}, REGISTRY, TODAY).cv.companies[0].projects != []


def test_show_projects_forced_for_text() -> None:
    """Text outputs resolve as if projects were shown (spec 010 §4.1): `show_projects` is a PDF
    setting, while a hand-excluded project stays hidden."""
    overrides = {
        "companies": {"acme": {"show_projects": False}},
        "layout": {"group_by_project": True},
    }
    plain = run(overrides)
    assert plain.cv.companies[0].projects == [] and plain.cv.layout.group_by_project is False
    text = resolve(PROFILE, clean(overrides), REGISTRY, TODAY, show_projects=True)
    acme = next(c for c in text.cv.companies if c.id == "acme")
    assert [p.id for p in acme.projects] == ["p1"] and text.cv.layout.group_by_project is True
    excluded = resolve(
        PROFILE,
        clean({"companies": {"acme": {"projects": {"p1": {"include": False}}}}}),
        REGISTRY,
        TODAY,
        show_projects=True,
    )
    assert excluded.cv.companies[0].projects == []


def test_expand_show_projects() -> None:
    from vacancy_aggregator.cv.projects import expand_show_projects

    assert expand_show_projects({}, ["a"]) == {}
    assert expand_show_projects({"show_projects": False, "lang": "en"}, ["a", "b"]) == {
        "lang": "en",
        "companies": {"a": {"show_projects": False}, "b": {"show_projects": False}},
    }
    # A company's own value wins over the legacy one.
    assert expand_show_projects(
        {"show_projects": False, "companies": {"a": {"show_projects": True}}}, ["a", "b"]
    ) == {"companies": {"a": {"show_projects": True}, "b": {"show_projects": False}}}


def test_core_skills() -> None:
    profile = PROFILE.model_copy(deep=True)
    profile.core_skills = ["Python", "FastAPI"]
    skills = {s.name: s for s in my_skills(profile, TODAY)}
    # Not in any stack: without years, hidden in «Навыки» by default (spec 018 §3.6).
    assert skills["Python"].core and skills["Python"].months is None and skills["Python"].hidden
    assert skills["FastAPI"].core and skills["FastAPI"].months == 65 and not skills["Kafka"].core
    assert list(skills)[-1] == "Python"  # after the ones with years
    profile.skill_options["Python"] = SkillOptions(hide_in_skills=False)
    assert not {s.name: s for s in my_skills(profile, TODAY)}["Python"].hidden
    profile.skill_options = {}
    res = resolve(profile, {}, REGISTRY, TODAY)
    assert res.cv.core_skills == ["Python", "FastAPI"]
    assert "Python" not in {s for g in res.cv.skills for s in g.skills}  # not shown by itself
    out = vacancy_skills(
        ["Python", "FastAPI"], profile=profile, overrides={}, resolution=res, registry=REGISTRY
    )
    assert [(s.name, s.status) for s in out] == [("Python", "core"), ("FastAPI", "in_cv")]
    overrides = clean({"core_skills": {"Python": False, "Go": True}})
    res = resolve(profile, overrides, REGISTRY, TODAY)
    assert res.cv.core_skills == ["FastAPI", "Go"]
    out = vacancy_skills(
        ["Python"], profile=profile, overrides=overrides, resolution=res, registry=REGISTRY
    )
    assert out[0].status == "none"


def test_profile_validation() -> None:
    with pytest.raises(ValidationError, match="повторяется id"):
        Profile.model_validate({"languages": [{"id": "a", "name": T("x"), "level": T("y")}] * 2})
    with pytest.raises(ValidationError, match="YYYY-MM"):
        Profile.model_validate({"companies": [{"id": "c", "name": "C", "start": "2024"}]})
    assert Profile().labels["present"].ru == "н.в."


async def test_pdf() -> None:
    from vacancy_aggregator.cv.pdf import PdfRenderer, page_count
    from vacancy_aggregator.cv.render import render_html

    renderer = PdfRenderer()
    try:
        pdf = await renderer.render(
            render_html(run({"companies": {"old": {"page_break": True}}}).cv)
        )
    except Exception as exc:  # no browser installed
        pytest.skip(f"no Chromium: {exc}")
    finally:
        await renderer.close()
    assert pdf.startswith(b"%PDF") and page_count(pdf) == 2


# --- ranking by skills (spec 011 §6; the score itself — test_skill_match_db) -------------------


def test_profile_and_variant_experience() -> None:
    from vacancy_aggregator.cv.match import profile_experience, variant_experience

    profile = PROFILE.model_copy(deep=True)
    profile.core_skills = ["Python"]
    mine = profile_experience(profile, REGISTRY, TODAY)
    # A core skill outside the stacks is claimed without years (spec 018 §3.6).
    assert mine["python"] is None
    assert mine["kafka"] == pytest.approx(34 / 12)
    # A variant without OldCo does not claim Kafka; its core skills — without years.
    overrides = clean({"companies": {"old": {"include": False}}, "core_skills": {"Go": True}})
    res = resolve(profile, overrides, REGISTRY, TODAY)
    claimed = variant_experience(profile, res, REGISTRY, TODAY)
    assert "kafka" not in claimed and claimed["python"] is None and claimed["go"] is None
    # A core skill in a stack keeps the stack's years.
    profile.core_skills = ["FastAPI"]
    assert profile_experience(profile, REGISTRY, TODAY)["fastapi"] == pytest.approx(65 / 12)
    # Excluded technologies are not claimed.
    res = resolve(profile, clean({"excluded_skills": {"Redis": True}}), REGISTRY, TODAY)
    assert "redis" not in variant_experience(profile, res, REGISTRY, TODAY)


def test_not_a_skill_is_not_claimed() -> None:
    """«Не навык» (007 §3.2) never becomes a key of «my skills» (#216): its marker
    (`NOT_SKILL`) holds a NUL character, which `jsonb` cannot store — the feed and `cv-matches`
    failed on such a key."""
    from vacancy_aggregator.cv.match import profile_experience, variant_experience

    profile = PROFILE.model_copy(deep=True)
    profile.core_skills = ["Python", "Английский язык"]
    profile.companies[0].stack.append("Английский язык")
    mine = profile_experience(profile, REGISTRY, TODAY)
    assert "python" in mine and all("\x00" not in k for k in mine)
    overrides = clean({"core_skills": {"Английский язык": True, "Go": True}})
    res = resolve(profile, overrides, REGISTRY, TODAY)
    claimed = variant_experience(profile, res, REGISTRY, TODAY)
    assert "go" in claimed and all("\x00" not in k for k in claimed)


# --- spec 018: skill options, stack order, categories in the profile ------------------------------


def _skills(res) -> dict[str, list[str]]:
    return {g.category: g.skills for g in res.cv.skills}


def test_hide_in_stacks_only() -> None:
    from vacancy_aggregator.cv.match import variant_experience

    res = run({"skills": {"Pytest": {"hide_in_stacks": True, "hide_in_skills": False}}})
    assert "Pytest" not in res.cv.companies[1].stack
    assert "Pytest" in _skills(res)["Фреймворки"]
    assert "tests" in achievements(res, "old")  # achievements stay
    assert not res.errors
    assert "pytest" in variant_experience(PROFILE, res, REGISTRY, TODAY)  # still claimed


def test_hidden_everywhere_and_vacancy_skills() -> None:
    from vacancy_aggregator.cv.match import variant_experience

    overrides = clean({"skills": {"React": {"hide_in_skills": True, "hide_in_stacks": True}}})
    res = resolve(PROFILE, overrides, REGISTRY, TODAY)
    assert "React" not in res.cv.companies[0].stack
    assert "React" not in _skills(res)["Фреймворки"]
    assert "ui" in achievements(res)  # achievements are a separate flag
    assert "react" in variant_experience(PROFILE, res, REGISTRY, TODAY)  # hidden, still claimed
    out = vacancy_skills(
        ["React"], profile=PROFILE, overrides=overrides, resolution=res, registry=REGISTRY
    )
    assert [(s.status, s.reasons) for s in out] == [("hidden", ["hidden", "stack_hidden"])]


def test_exclude() -> None:
    """«Исключить полностью» (spec 018 §3.1, §3.2): nowhere in the text, not claimed, its own
    achievements off by default; a skill without a mention (§3.6) is excluded too."""
    from vacancy_aggregator.cv.match import profile_experience, variant_experience
    from vacancy_aggregator.cv.model import SkillOptions

    profile = PROFILE.model_copy(deep=True)
    profile.core_skills = ["Python"]
    overrides = clean(
        {
            "skills": {
                "React": {"exclude": True, "hide_in_stacks": False},  # exclude wins
                "python": {"exclude": True},
                "Go": {"exclude": True, "hide_in_skills": False},
            },
            "core_skills": {"Go": True},
        }
    )
    res = resolve(profile, overrides, REGISTRY, TODAY)
    assert "React" not in res.cv.companies[0].stack and "React" not in _skills(res)["Фреймворки"]
    assert "ui" not in achievements(res)
    assert res.elements["companies.acme.achievements.ui"].auto is False
    assert all("Go" not in g for g in _skills(res).values())  # excluded: not even shown
    claimed = variant_experience(profile, res, REGISTRY, TODAY)
    assert "react" not in claimed and "python" not in claimed and "fastapi" in claimed
    out = vacancy_skills(
        ["React", "Python"], profile=profile, overrides=overrides, resolution=res, registry=REGISTRY
    )
    assert [(s.status, s.reasons) for s in out] == [
        ("hidden", ["excluded"]),
        ("core", ["excluded"]),
    ]
    forced = run(
        {
            "skills": {"React": {"exclude": True}},
            "companies": {"acme": {"achievements": {"ui": {"include": True}}}},
        }
    )
    assert "ui" in achievements(forced)
    # The profile's own flag: the ranking by the profile.
    profile.skill_options["Kafka"] = SkillOptions(exclude=True)
    mine = profile_experience(profile, REGISTRY, TODAY)
    assert "kafka" not in mine and "redis" in mine


def test_alias() -> None:
    from vacancy_aggregator.cv.match import variant_experience
    from vacancy_aggregator.cv.model import SkillOptions

    profile = PROFILE.model_copy(deep=True)
    profile.skill_options["PostgreSQL"] = SkillOptions(alias="Postgres")
    res = resolve(profile, {}, REGISTRY, TODAY)
    assert "Postgres" in res.cv.companies[0].stack
    db = next(g for g in res.cv.skills if g.category == "СУБД")
    assert db.skills[0] == "Postgres" and db.names[0] == "PostgreSQL"
    assert "postgresql" in variant_experience(profile, res, REGISTRY, TODAY)
    out = vacancy_skills(
        ["postgres"], profile=profile, overrides={}, resolution=res, registry=REGISTRY
    )
    assert out[0].status == "in_cv"
    # A variant takes it back.
    back = resolve(profile, clean({"skills": {"PostgreSQL": {"alias": ""}}}), REGISTRY, TODAY)
    assert "PostgreSQL" in back.cv.companies[0].stack
    # Two shown skills with the same shown name: a warning.
    same = resolve(profile, clean({"skills": {"Redis": {"alias": "postgres"}}}), REGISTRY, TODAY)
    assert any("показываются одинаково" in i.message for i in same.issues)


def test_stack_order() -> None:
    res = run({"companies": {"old": {"stack_order": ["PostgreSQL", "Kafka"]}}})
    assert res.cv.companies[1].stack == ["PostgreSQL", "Kafka", "FastAPI", "Pytest"]
    # Added by the variant: after the profile's, unless ordered.
    res = run({"companies": {"old": {"stack": {"aiohttp": True}, "stack_order": ["Kafka"]}}})
    assert res.cv.companies[1].stack == ["Kafka", "FastAPI", "Pytest", "PostgreSQL", "aiohttp"]


def test_profile_categories() -> None:
    profile = PROFILE.model_copy(deep=True)
    db = next(c for c in profile.skill_categories if c.id == "СУБД")
    db.skills = ["Redis", "PostgreSQL"]
    db.name = Text(ru="Базы", en=None)
    res = resolve(profile, {"lang": "en"}, REGISTRY, TODAY)
    group = next(g for g in res.cv.skills if g.category == "СУБД")
    assert group.skills == ["Redis", "PostgreSQL"] and group.name == "Базы"  # no en: ru
    # A skill outside every category is not shown; out of the stacks — a warning.
    shown_go = {"core_skills": {"Go": True}, "skills": {"Go": {"hide_in_skills": False}}}
    res = resolve(profile, clean(shown_go), REGISTRY, TODAY)
    assert all("Go" not in g.skills for g in res.cv.skills)
    assert any("нет категории" in i.message for i in res.issues)
    with pytest.raises(ValidationError):
        Profile.model_validate(
            {"skill_categories": [{"id": "a", "name": T("A")}, {"id": "a", "name": T("B")}]}
        )


def test_contact_off_by_default() -> None:
    """A contact marked «по умолчанию выключен» is out until a variant includes it (009 §4.2)."""
    linkedin = Contact(id="in", kind="linkedin", label="ivan", off_by_default=True)
    profile = PROFILE.model_copy(update={"contacts": [*PROFILE.contacts, linkedin]})

    def contacts(overrides: dict) -> tuple[list[str], bool, bool]:
        res = resolve(profile, clean(overrides), REGISTRY, TODAY)
        state = res.elements["contacts.in"]
        return [c.id for c in res.cv.contacts], state.included, state.auto

    assert contacts({}) == (["tg"], False, False)
    assert contacts({"contacts": {"in": {"include": True}}}) == (["tg", "in"], True, False)
    assert contacts({"contacts": {"tg": {"include": False}}}) == ([], False, False)


def test_variant_categories() -> None:
    """Spec 018 §3.8: the variant's groups — differences over the profile's."""
    overrides = {
        "skill_categories": {
            "СУБД": {"name": T("Базы данных"), "skills": {"Kafka": True, "Redis": False}},
            "Брокеры": {"include": False},
            "ai": {"name": T("AI", "AI tools"), "skills": {"FastAPI": True}},
        },
        "category_order": ["ai", "СУБД"],
        "skill_order": {"СУБД": ["Kafka"]},
    }
    res = run(overrides)
    assert [(g.category, g.name, g.skills) for g in res.cv.skills] == [
        ("ai", "AI", ["FastAPI"]),
        ("СУБД", "Базы данных", ["Kafka", "PostgreSQL"]),
        ("Фреймворки", "Фреймворки", ["FastAPI", "React"]),
    ]
    assert not res.errors
    # The English name stays the profile's where the variant sets only ru.
    en = run({**overrides, "lang": "en"})
    assert [g.name for g in en.cv.skills] == ["AI tools", "Databases", "Frameworks"]
    # A child brings the hidden group back; the parent's own group can be hidden by it.
    child = {"skill_categories": {"Брокеры": {"include": True}, "ai": {"include": False}}}
    res = run(merge(overrides, child))
    assert [g.category for g in res.cv.skills] == ["СУБД", "Фреймворки", "Брокеры"]
    # Profile edits reach the variant where it did not override them.
    profile = PROFILE.model_copy(deep=True)
    db = next(c for c in profile.skill_categories if c.id == "СУБД")
    db.skills.append("Pytest")
    db.name = Text(ru="СУБД", en="DBMS")
    shown = {**overrides, "lang": "en", "skills": {"Pytest": {"hide_in_skills": False}}}
    res = resolve(profile, clean(shown), REGISTRY, TODAY)
    group = next(g for g in res.cv.skills if g.category == "СУБД")
    assert group.name == "DBMS" and group.skills == ["Kafka", "PostgreSQL", "Pytest"]
    # An override of a group gone from the profile, without a name — an orphan.
    res = run({"skill_categories": {"gone": {"skills": {"Kafka": True}}}})
    assert any(i.ref == "orphan:skill_categories.gone" for i in res.issues)
    assert all(g.category != "gone" for g in res.cv.skills)
    # «Нет категории» — by the variant's groups.
    go = {"core_skills": {"Go": True}, "skills": {"Go": {"hide_in_skills": False}}}
    res = run({**go, "skill_categories": {"ai": {"name": T("AI"), "skills": {"Go": True}}}})
    assert _skills(res)["ai"] == ["Go"]
    assert not any("нет категории" in i.message for i in res.issues)


def test_rename_skill_in_variant_categories() -> None:
    overrides = {"skill_categories": {"a": {"skills": {"redis": False}}, "b": {"include": False}}}
    assert rename_in_overrides(overrides, "Redis", "KeyDB") == {
        "skill_categories": {"a": {"skills": {"KeyDB": False}}, "b": {"include": False}}
    }


def test_off_by_default_items() -> None:
    """Spec 009 §3.1: any item a variant includes can be off by default in the profile."""
    profile = PROFILE.model_copy(deep=True)
    acme, old = profile.companies
    old.off_by_default = True
    acme.projects[0].off_by_default = True
    next(a for a in acme.achievements if a.id == "cache").off_by_default = True
    profile.education[0].off_by_default = True
    profile.languages[0].off_by_default = True
    next(c for c in profile.skill_categories if c.id == "Брокеры").off_by_default = True

    # Stored only when set: older documents stay as they were.
    assert "off_by_default" not in PROFILE.model_dump()["companies"][1]
    assert profile.model_dump()["companies"][1]["off_by_default"] is True

    def go(overrides: dict):
        return resolve(profile, clean(overrides), REGISTRY, TODAY)

    res = go({})
    assert [c.id for c in res.cv.companies] == ["acme"]
    assert res.cv.about.startswith("Разработчик с 2-летним")  # OldCo is not counted
    assert res.elements["companies.old"].model_dump() == {"included": False, "auto": False}
    # The project is out with its achievements (as excluded by hand, spec 010 §5).
    assert res.cv.companies[0].projects == [] and "ui" not in achievements(res)
    assert "cache" not in achievements(res)
    assert not res.cv.education and not res.cv.languages
    assert all(g.category != "Брокеры" for g in res.cv.skills)

    res = go(
        {
            "companies": {
                "old": {"include": True},
                "acme": {
                    "projects": {"p1": {"include": True}},
                    "achievements": {"cache": {"include": True}},
                },
            },
            "education": {"uni": {"include": True}},
            "languages": {"en": {"include": True}},
            "skill_categories": {"Брокеры": {"include": True}},
        }
    )
    assert [c.id for c in res.cv.companies] == ["acme", "old"]
    assert res.cv.about.startswith("Разработчик с 5-летним")
    assert {"ui", "cache"} <= set(achievements(res))
    assert res.cv.companies[0].projects and res.cv.education and res.cv.languages
    assert any(g.category == "Брокеры" for g in res.cv.skills)
    assert res.elements["companies.old"].model_dump() == {"included": True, "auto": False}

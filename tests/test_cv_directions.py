"""Resume directions (spec 031): applying, resolving, «Сделать основным», deleting. A synthetic
profile, no personal data."""

from datetime import date
from typing import Any

import pytest
from pydantic import ValidationError

from vacancy_aggregator.cv.direction_ops import (
    DirectionError,
    VariantDoc,
    make_base,
    remove_direction,
)
from vacancy_aggregator.cv.edits import summarize
from vacancy_aggregator.cv.model import Profile, merge
from vacancy_aggregator.cv.refs import rename_in_profile
from vacancy_aggregator.cv.resolve import resolve
from vacancy_aggregator.domain.cv.directions import _rename_in
from vacancy_aggregator.skills.registry import parse_registry

TODAY = date(2026, 11, 15)
REGISTRY = parse_registry(
    {
        "skills": [
            {"name": n}
            for n in ["FastAPI", "PostgreSQL", "React", "TypeScript", "Redis", "PyTorch", "Docker"]
        ]
    }
)


def T(ru: str | None, en: str | None = None) -> dict[str, Any]:
    return {"ru": ru, "en": en}


def profile_data() -> dict[str, Any]:
    return {
        "name": T("Иван Петров", "Ivan Petrov"),
        "about": T("Бэкенд, {years} лет", "Backend, {years} years"),
        "about_by_level": {"lead": T("Лид бэкенда", "Backend lead")},
        "levels": {
            "senior": {
                "position": T("Senior-разработчик", "Senior Engineer"),
                "title": T("Senior {direction}-разработчик", "Senior {direction} Engineer"),
            },
            "middle": {
                "position": T("Разработчик", "Engineer"),
                "title": T("{direction}-разработчик", "{direction} Engineer"),
            },
        },
        "companies": [
            {
                "id": "x5",
                "name": "Shop",
                "start": "2024-01",
                "positions": [
                    {
                        "level": "senior",
                        "title": T("Senior Python-разработчик", "Senior Python Engineer"),
                        "by_direction": {"fs": T("Senior Fullstack", "Senior Fullstack")},
                    },
                    {"level": "middle"},
                ],
                "stack": ["FastAPI", "React", "TypeScript", "PostgreSQL", "PyTorch"],
                "achievements": [
                    {"id": "api", "text": T("Сделал API", "Built an API"), "skills": ["FastAPI"]},
                    {
                        "id": "ui",
                        "text": T("Сделал микрофронтенд", "Built a micro-frontend"),
                        "skills": ["React", "TypeScript"],
                        "directions": ["fs"],
                    },
                    {
                        "id": "ml",
                        "text": T("Обучил модель", "Trained a model"),
                        "directions": ["ml"],
                    },
                    {
                        "id": "be",
                        "text": T("Только бэкенд", "Backend only"),
                        "directions": ["be"],
                    },
                ],
            },
            {
                "id": "old",
                "name": "Bank",
                "start": "2020-01",
                "end": "2023-12",
                "positions": [{"level": "senior"}, {"level": "middle"}],
                "stack": ["FastAPI", "Redis", "Docker"],
                "achievements": [{"id": "cache", "text": T("Кэш", "Cache")}],
            },
        ],
        "skill_categories": [
            {"id": "be", "name": T("Бэкенд", "Backend"), "skills": ["FastAPI", "Redis", "Docker"]},
            {"id": "db", "name": T("СУБД", "Databases"), "skills": ["PostgreSQL"]},
            {
                "id": "fe",
                "name": T("Фронтенд", "Frontend"),
                "skills": ["React", "TypeScript"],
                "off_by_default": True,
            },
            {"id": "ai", "name": T("ML", "ML"), "skills": ["PyTorch"]},
        ],
        "skill_options": {
            "React": {"exclude": True},
            "TypeScript": {"hide_in_skills": True, "hide_in_stacks": True},
            "PyTorch": {"hide_in_skills": True},
            "Docker": {"alias": "Docker / Compose"},
        },
        "directions": [
            {"id": "be", "specialization": "Backend", "title": T("Python", "Python")},
            {
                "id": "fs",
                "specialization": "Fullstack",
                "levels": {"senior": {"title": T("Senior Fullstack-разработчик", None)}},
                "about": T("Фулстек, {years} лет", "Fullstack, {years} years"),
                "skill_options": {
                    "React": {"exclude": False},
                    "TypeScript": {"hide_in_skills": False, "hide_in_stacks": False},
                    "Redis": {"hide_in_skills": True},
                },
                "skill_categories": {"fe": {"include": True}, "be": {"skills": {"Docker": False}}},
                "category_order": ["fe"],
            },
            {
                "id": "ml",
                "specialization": "AI/ML",
                "title": T("ML", "ML"),
                "about_by_level": {"middle": T("ML-инженер", "ML engineer")},
                "skill_options": {"PyTorch": {"hide_in_skills": False}},
                "skill_categories": {"ai": {"name": T("Машинное обучение", "Machine learning")}},
            },
        ],
    }


PROFILE = Profile.model_validate(profile_data())


def cv(overrides: dict[str, Any], profile: Profile = PROFILE):
    return resolve(profile, overrides, REGISTRY, TODAY)


def company(resolution, cid: str):
    return next(c for c in resolution.cv.companies if c.id == cid)


def groups(resolution) -> dict[str, list[str]]:
    return {g.category: g.skills for g in resolution.cv.skills}


# --- resolving -----------------------------------------------------------------------------------


def test_base_direction_is_the_profile() -> None:
    r = cv({"lang": "ru"})
    assert r.cv.direction == "Backend"
    assert r.cv.title == "Senior Python-разработчик"
    x5 = company(r, "x5")
    assert "React" not in x5.stack and "TypeScript" not in x5.stack
    assert [a.id for a in x5.achievements] == ["api", "be"]
    assert x5.position == "Senior Python-разработчик"
    assert "fe" not in groups(r)
    assert "react" in r.cv.excluded_from_match


def test_additional_direction() -> None:
    r = cv({"lang": "ru", "direction": "fs"})
    assert r.cv.direction == "Fullstack"
    assert r.cv.title == "Senior Fullstack-разработчик"
    assert r.cv.about.startswith("Фулстек")
    x5 = company(r, "x5")
    assert x5.stack[:3] == ["FastAPI", "React", "TypeScript"]
    assert [a.id for a in x5.achievements] == ["api", "ui"]
    assert x5.position == "Senior Fullstack"
    assert company(r, "old").position == "Senior-разработчик"
    g = groups(r)
    assert next(iter(g)) == "fe" and g["fe"] == ["React", "TypeScript"]
    assert g["be"] == ["FastAPI"]  # Redis hidden, Docker out of the group
    assert "react" not in r.cv.excluded_from_match
    assert not r.errors


def test_direction_about_by_level_and_spelling() -> None:
    r = cv({"lang": "en", "direction": "ml", "level": "middle"})
    assert r.cv.title == "ML Engineer"
    assert r.cv.about == "ML engineer"
    assert groups(r)["ai"] == ["PyTorch"]
    assert r.cv.skills[-1].name == "Machine learning"
    lead = cv({"lang": "ru", "direction": "ml", "level": "lead"})
    assert lead.cv.about == "Лид бэкенда"  # the profile's level text, the direction has none


def test_variant_values_win_over_the_direction() -> None:
    # A parent's explicit exclusion is stronger than the child's direction (§4.1).
    r = cv(merge({"skills": {"React": {"exclude": True}}}, {"direction": "fs"}))
    assert "React" not in company(r, "x5").stack
    own = cv({"direction": "fs", "companies": {"x5": {"position_title": T("Своя", "Own")}}})
    assert company(own, "x5").position == "Своя"
    included = cv({"companies": {"x5": {"achievements": {"ui": {"include": True}}}}})
    assert "ui" in [a.id for a in company(included, "x5").achievements]


def test_errors() -> None:
    orphan = cv({"direction": "gone"})
    assert any(i.ref == "orphan:direction" for i in orphan.errors)
    data = profile_data()
    data["directions"] = []
    for c in data["companies"]:
        for a in c["achievements"]:
            a.pop("directions", None)
        for p in c["positions"]:
            p.pop("by_direction", None)
    bare = cv({}, Profile.model_validate(data))
    assert any("{direction}" in i.message for i in bare.errors)


def test_profile_checks() -> None:
    data = profile_data()
    data["directions"][1]["specialization"] = "backend"
    with pytest.raises(ValidationError, match="специализация"):
        Profile.model_validate(data)
    data = profile_data()
    data["directions"][0]["skill_options"] = {"React": {"exclude": False}}
    with pytest.raises(ValidationError, match="основного"):
        Profile.model_validate(data)
    data = profile_data()
    data["companies"][0]["positions"][0]["by_direction"] = {"be": T("x", "x")}
    with pytest.raises(ValidationError, match="основного"):
        Profile.model_validate(data)


def test_old_documents_unchanged() -> None:
    data = profile_data()
    data.pop("directions")
    for c in data["companies"]:
        for a in c["achievements"]:
            a.pop("directions", None)
        for p in c["positions"]:
            p.pop("by_direction", None)
    dumped = Profile.model_validate(data).model_dump(mode="json")
    assert "directions" not in dumped
    assert all("by_direction" not in p for c in dumped["companies"] for p in c["positions"])
    assert all("directions" not in a for c in dumped["companies"] for a in c["achievements"])


# --- «Сделать основным», deleting ----------------------------------------------------------------

VARIANTS = {
    1: VariantDoc(own={"lang": "ru"}),
    2: VariantDoc(own={"lang": "en", "direction": "fs"}),
    3: VariantDoc(own={"level": "middle"}, parent=2),
    4: VariantDoc(own={"direction": "ml", "level": "lead"}, parent=1),
    5: VariantDoc(own={"skills": {"React": {"exclude": True}}}),
    6: VariantDoc(own={"direction": "fs"}, parent=5),
    7: VariantDoc(own={"level": "middle"}, base={"direction": "ml", "lang": "en"}),
    8: VariantDoc(own={"direction": "fs", "level": "lead"}),
    9: VariantDoc(own={"direction": "fs", "companies": {"x5": {"position": "middle"}}}),
}


def chain(vid: int, variants: dict[int, VariantDoc], own: dict[int, dict]) -> dict[str, Any]:
    ids = [vid]
    while (parent := variants[ids[-1]].parent) is not None:
        ids.append(parent)
    return merge(variants[ids[-1]].base, *(own.get(i, variants[i].own) for i in reversed(ids)))


def resumes(profile: Profile, own: dict[int, dict]) -> dict[int, Any]:
    out = {}
    for vid in VARIANTS:
        r = cv(chain(vid, VARIANTS, own), profile)
        out[vid] = r.cv.model_dump(exclude={"direction", "direction_title"})
    return out


@pytest.mark.parametrize("target", ["fs", "ml"])
def test_make_base_keeps_every_resume(target: str) -> None:
    before = resumes(PROFILE, {})
    done = make_base(PROFILE, VARIANTS, target)
    assert done.profile.directions[0].id == target
    assert not done.profile.directions[0].has_diffs
    after = resumes(done.profile, done.variants)
    for vid in VARIANTS:
        assert after[vid] == before[vid], vid
    # Roots without a direction now name the former base.
    assert done.variants[1]["direction"] == "be"
    assert done.variants[5]["direction"] == "be"
    assert 7 not in done.variants  # its snapshot base sets the direction


def test_make_base_back_and_forth() -> None:
    before = resumes(PROFILE, {})
    there = make_base(PROFILE, VARIANTS, "fs")
    variants = {
        k: VariantDoc(own=there.variants.get(k, v.own), parent=v.parent, base=v.base)
        for k, v in VARIANTS.items()
    }
    back = make_base(there.profile, variants, "be")
    own = {k: back.variants.get(k, v.own) for k, v in variants.items()}
    assert resumes(back.profile, own) == before


def test_make_base_refuses() -> None:
    with pytest.raises(DirectionError):
        make_base(PROFILE, VARIANTS, "be")
    with pytest.raises(DirectionError):
        make_base(PROFILE, VARIANTS, "nope")


@pytest.mark.parametrize("removed", ["fs", "ml"])
def test_remove_keeps_every_resume(removed: str) -> None:
    before = resumes(PROFILE, {})
    done = remove_direction(PROFILE, VARIANTS, removed, REGISTRY, TODAY)
    assert removed not in [d.id for d in done.profile.directions]
    after = resumes(done.profile, done.variants)
    for vid in VARIANTS:
        assert after[vid] == before[vid], vid
    for own in done.variants.values():
        assert own.get("direction") != removed
    x5 = next(c for c in done.profile.companies if c.id == "x5")
    only_for_it = next(a for a in x5.achievements if a.id == ("ui" if removed == "fs" else "ml"))
    assert only_for_it.directions == [] and only_for_it.off_by_default


def test_remove_base_last() -> None:
    with pytest.raises(DirectionError):
        remove_direction(PROFILE, VARIANTS, "be", REGISTRY, TODAY)


def test_rename_specialization_in_documents() -> None:
    doc = PROFILE.model_dump(mode="json")
    renamed = _rename_in(doc, "fullstack", "Full-stack")
    assert [d["specialization"] for d in renamed["directions"]] == [
        "Backend",
        "Full-stack",
        "AI/ML",
    ]
    assert _rename_in(doc, "Nothing", "X") is doc


def test_rename_skill_in_directions() -> None:
    doc = rename_in_profile(PROFILE.model_dump(mode="json"), "React", "React.js")
    fs = doc["directions"][1]
    assert "React.js" in fs["skill_options"] and "React" not in fs["skill_options"]
    renamed = rename_in_profile(PROFILE.model_dump(mode="json"), "Docker", "Docker Engine")
    assert renamed["directions"][1]["skill_categories"]["be"]["skills"] == {"Docker Engine": False}


def test_position_title_is_an_edit() -> None:
    own = {"direction": "fs", "companies": {"x5": {"position_title": T("A", "B")}}}
    edits = summarize(own, PROFILE)
    assert edits.count == 1 and edits.summary == ["компании: должность 1"]

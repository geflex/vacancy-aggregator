"""Resumes without levels: the old documents seen by a level, converted chains (spec 031 §5).
A synthetic profile in the format before 031, no personal data."""

import copy
from datetime import date

from vacancy_aggregator.cv.levels import profile_for_level, profile_has_levels
from vacancy_aggregator.cv.levels_convert import Converter
from vacancy_aggregator.cv.model import Profile, clean, merge
from vacancy_aggregator.cv.resolve import resolve
from vacancy_aggregator.skills.registry import parse_registry

TODAY = date(2026, 11, 16)
REGISTRY = parse_registry({"skills": [{"name": "FastAPI"}, {"name": "React"}]})


def T(ru: str | None, en: str | None = None) -> dict:
    return {"ru": ru, "en": en}


OLD = {
    "name": T("Иван", "Ivan"),
    "levels": {"lead": {"grade": T("Тимлид", "Team Lead")}},
    "about": T("Общий", "Common"),
    "about_by_level": {"middle": T("Мидл", "Middle about")},
    "companies": [
        {
            "id": "acme",
            "name": "Acme",
            "start": "2024-01",
            "positions": [
                {"level": "lead", "title": None},
                {"level": "senior", "title": T("Senior Dev", "Senior Dev")},
                {"level": "middle", "title": T("Dev", "Dev")},
            ],
            "stack": ["FastAPI", "React"],
            "achievements": [
                {"id": "a-lead", "text": T("Возглавил", "Led"), "levels": ["lead"]},
                {"id": "a-mid", "text": T("Сделал", "Did"), "levels": ["middle", "senior"]},
                {"id": "a-all", "text": T("Всегда", "Always"), "skills": ["React"]},
                {"id": "a-grade", "text": T("Был {grade}, {{grade}}", "Was {grade}")},
            ],
        },
        {
            "id": "beta",
            "name": "Beta",
            "start": "2020-01",
            "end": "2023-12",
            "positions": [{"level": "middle"}, {"level": "junior", "title": T("Dev", "Dev")}],
            "stack": ["FastAPI"],
            "achievements": [{"id": "b1", "text": T("Тесты", "Tests")}],
        },
    ],
}


def texts(res, company: str = "acme") -> dict[str, str]:
    return {a.id: a.text for c in res.cv.companies if c.id == company for a in c.achievements}


def test_profile_for_level() -> None:
    assert profile_has_levels(OLD)
    senior = Profile.model_validate(profile_for_level(OLD, "senior"))
    assert senior.title.get("ru") == "Senior-разработчик"  # the old catalog's default
    assert senior.about.get("ru") == "Общий"
    acme, beta = senior.companies
    # The senior one first, then down from the top; ids are the levels.
    assert [(p.id, p.title.get("ru")) for p in acme.positions] == [
        ("senior", "Senior Dev"),
        ("lead", "Ведущий разработчик"),
        ("middle", "Dev"),
    ]
    assert [(p.id, p.title.get("ru")) for p in beta.positions] == [
        ("middle", "Разработчик"),
        ("junior", "Dev"),
    ]
    offs = {a.id: a.off_by_default for a in acme.achievements}
    assert offs == {"a-lead": True, "a-mid": False, "a-all": False, "a-grade": False}
    assert acme.achievements[3].text.get("ru") == "Был Senior, {{grade}}"
    middle = Profile.model_validate(profile_for_level(OLD, "middle"))
    assert middle.about.get("ru") == "Мидл" and middle.title.get("en") == "Software Engineer"
    lead = Profile.model_validate(profile_for_level(OLD, "lead"))
    assert lead.companies[0].achievements[3].text.get("en") == "Was Team Lead"


def test_same_position_texts_are_one() -> None:
    doc = copy.deepcopy(OLD)
    doc["companies"][1]["positions"] = [
        {"level": "senior", "title": T("Dev", "Dev")},
        {"level": "middle", "title": T("Dev", "Dev")},
    ]
    beta = Profile.model_validate(profile_for_level(doc, "middle")).companies[1]
    assert [p.id for p in beta.positions] == ["senior"]


def test_read_without_the_step() -> None:
    """A document with levels read as it is (spec 031 §5.3): the senior view, no level."""
    profile = Profile.model_validate(OLD)
    assert profile.title.get("en") == "Senior Software Engineer"
    assert clean({"level": "middle", "lang": "en"}) == {"lang": "en"}


CHAINS: dict[str, list[dict]] = {
    "senior": [{}],
    "middle": [{"level": "middle", "lang": "ru"}],
    "middle → lead": [{"level": "middle", "lang": "ru"}, {"level": "lead"}],
    "lead, a catalog position": [{"level": "lead", "companies": {"beta": {"position": "senior"}}}],
    "own title with grade → lead": [
        {"level": "middle", "title": T("{grade} Python", "{grade} Python")},
        {"level": "lead", "lang": "en"},
    ],
    "own file name": [{"layout": {"filename": "cv_{grade}"}}, {"level": "lead"}],
    "included by hand": [
        {"level": "middle", "companies": {"acme": {"achievements": {"a-lead": {"include": True}}}}},
        {"level": "lead", "skills": {"React": {"exclude": True}}},
    ],
}


def test_chains_keep_their_resumes() -> None:
    conv = Converter(OLD, REGISTRY, TODAY)
    for name, old in CHAINS.items():
        new = conv.convert(old)
        assert len(new) == len(old)
        assert all("level" not in layer for layer in new), name
        assert conv.check(old, new) == [], name
        for i in range(1, len(old)):  # every layer is a variant: the ancestors keep theirs too
            assert conv.check(old[:i], new[:i]) == [], name


def test_what_a_lead_child_gets() -> None:
    conv = Converter(OLD, REGISTRY, TODAY)
    old = CHAINS["middle → lead"]
    parent, child = conv.convert(old)
    assert parent["companies"]["acme"]["position"] == "middle"
    assert parent["layout"] == {"filename": "{name}_Middle_Python"}
    res = resolve(conv.new, merge(parent, child), REGISTRY, TODAY)
    acme = res.cv.companies[0]
    assert acme.position == "Ведущий разработчик"
    assert set(texts(res)) == {"a-lead", "a-all", "a-grade"}
    assert texts(res)["a-grade"] == "Был Тимлид, {grade}"
    assert res.cv.layout.filename == "Ivan_Team_Lead_Python.pdf"


def test_a_catalog_position_becomes_an_own_text() -> None:
    conv = Converter(OLD, REGISTRY, TODAY)
    [layer] = conv.convert(CHAINS["lead, a catalog position"])
    assert layer["companies"]["beta"] == {
        "position_text": T("Senior-разработчик", "Senior Software Engineer")
    }


def test_a_snapshot_base_is_fixed() -> None:
    conv = Converter(OLD, REGISTRY, TODAY)
    [base] = conv.convert([{"level": "middle"}])
    old = [{"level": "middle"}, {"lang": "en"}]
    new = conv.convert(old, [base])
    assert new[0] == base and conv.check(old, new) == []


def test_check_finds_what_cannot_be_kept() -> None:
    """`{grade}` in a text a variant cannot override (education) differs at another level."""
    doc = copy.deepcopy(OLD)
    doc["education"] = [{"id": "e", "name": T("Школа {grade}", "School {grade}"), "end": 2010}]
    conv = Converter(doc, REGISTRY, TODAY)
    old = [{"level": "middle"}]
    problems = conv.check(old, conv.convert(old))
    assert problems and "education" in problems[0]

"""The fill step's reply, input and normalization, and the `llm` values over a collection
(spec 047 §4, §6.3) — pure functions, no database."""

from typing import Any

from vacancy_aggregator.domain.source_metadata import keep_filled
from vacancy_aggregator.metadata import material
from vacancy_aggregator.metadata.schema import MetadataFillReply
from vacancy_aggregator.places import parse_places
from vacancy_aggregator.skills import Registry, SkillEntry
from vacancy_aggregator.specializations import SpecializationEntry, SpecializationRegistry

PLACES = parse_places(
    {
        "countries": [
            {"name": "Россия", "code": "RU", "synonyms": ["Russia"], "cities": ["Москва"]},
            {"name": "Польша", "code": "PL", "synonyms": ["Poland", "Польша"]},
        ],
        "regions": [{"name": "Весь мир", "synonyms": ["Worldwide", "Global"]}],
    }
)
SKILLS = Registry(
    [
        SkillEntry("Python", ("питон",)),
        SkillEntry("Kafka"),
        SkillEntry("Казахстан", not_skill=True),
    ]
)
SPECIALIZATIONS = SpecializationRegistry(
    [SpecializationEntry("Backend", ("бэкенд",)), SpecializationEntry("Data")]
)

CURRENT: dict[str, Any] = {
    "work_format": ["office"],
    "skills": [{"name": "Python"}, {"name": "Kafka", "extracted": True}],
}


def normalize(reply: MetadataFillReply, current: dict[str, Any] | None = None):
    return material.normalize(
        reply,
        CURRENT if current is None else current,
        places=PLACES,
        skills=SKILLS,
        specializations=SPECIALIZATIONS,
    )


# --- the reply -----------------------------------------------------------------------------------


def test_reply_drops_unknown_and_empty_fields() -> None:
    reply = MetadataFillReply.model_validate(
        {
            "company": "",
            "employment": "full",
            "language": "en",
            "tags": ["python"],
            "place": ["Россия"],
            "title": "Python developer",
            "reasons": {"employment": " Указана занятость ", "language": "не наше", "x": "y"},
        }
    )
    assert reply.provided() == {"employment": "full"}
    assert reply.reasons == {"employment": "Указана занятость"}


# --- normalization -------------------------------------------------------------------------------


def test_english_is_normalized_like_the_extractor() -> None:
    for raw in ("B1+", "В2", "b2", "Upper-Intermediate", "свободный", "native"):
        got = normalize(MetadataFillReply(english_level=raw))
        assert "english_level" in got.values, raw
    assert normalize(MetadataFillReply(english_level="B1+")).values["english_level"] == "B1"
    assert normalize(MetadataFillReply(english_level="В2")).values["english_level"] == "B2"
    assert normalize(MetadataFillReply(english_level="свободный")).values["english_level"] == "C1"
    unclear = normalize(MetadataFillReply(english_level="хороший"))
    assert "english_level" not in unclear.values
    assert any("Английский" in w for w in unclear.warnings)


def test_remote_country_needs_a_remote_format() -> None:
    reply = MetadataFillReply(work_format=["Remote"], remote_country=["Global", "Москва"])
    got = normalize(reply, {})
    assert got.values["work_format"] == ["remote"]
    assert got.values["remote_country"] == ["Весь мир", "Россия"]
    # No remote in the reply and the current format is office: nothing to propose.
    office = normalize(MetadataFillReply(remote_country=["Global"]))
    assert "remote_country" not in office.values
    assert any("удалённую работу" in w for w in office.warnings)
    # The current format is remote: the country is proposed.
    remote = normalize(MetadataFillReply(remote_country=["Poland"]), {"work_format": ["remote"]})
    assert remote.values["remote_country"] == ["Польша"]


def test_skills_are_canonical_and_merged_with_the_current() -> None:
    reply = MetadataFillReply.model_validate(
        {
            "skills": [
                {"name": "питон"},
                {"name": "Kafka", "min_years": "3 года"},
                {"name": "Kubernetes", "optional": "да"},
                {"name": "Казахстан"},
            ]
        }
    )
    got = normalize(reply)
    skills = got.values["skills"]
    assert [s["name"] for s in skills] == ["Python", "Kafka", "Kubernetes"]
    # The existing ones keep their details and marks; the new one is marked as found.
    assert skills[0] == {"name": "Python"}
    assert skills[1] == {"name": "Kafka", "extracted": True}
    assert skills[2] == {"name": "Kubernetes", "optional": True, "extracted": True}
    assert any("не навык" in w for w in got.warnings)
    # The same list again is not a proposal.
    assert "skills" not in normalize(MetadataFillReply(skills=[{"name": "Python"}])).values


def test_specializations_and_lists_are_canonical() -> None:
    got = normalize(
        MetadataFillReply.model_validate(
            {
                "specialization": ["бэкенд", "Frontend", "Backend"],
                "location": ["Москва", " Москва ", ""],
                "contacts": ["hr@acme.ru", "hr@acme.ru"],
            }
        ),
        {},
    )
    assert got.values["specialization"] == ["Backend", "Frontend"]
    assert got.values["location"] == ["Москва"]
    assert got.values["contacts"] == ["hr@acme.ru"]


def test_salary_and_numbers() -> None:
    got = normalize(
        MetadataFillReply.model_validate(
            {
                "salary_from": "от 100 000",
                "salary_period": "в месяц",
                "salary_gross": "до вычета налогов",
                "experience_min": "3–6 лет",
            }
        ),
        {},
    )
    assert got.values == {
        "salary_from": 100000,
        "salary_period": "month",
        "salary_gross": True,
        "experience_min": 3,
    }
    bad = normalize(MetadataFillReply.model_validate({"experience_min": "много"}))
    assert "experience_min" not in bad.values
    assert any("Мин. опыт" in w for w in bad.warnings)


# --- the input -----------------------------------------------------------------------------------


def test_input_truncates_the_description_and_lists_the_current_values() -> None:
    built = material.build_input(
        title="Python developer",
        source_metadata=CURRENT,
        origin={"work_format": "platform", "skills": "platform"},
        description="я" * (material.MAX_DESCRIPTION + 10),
        places=PLACES,
        specializations=SPECIALIZATIONS,
    )
    assert f"обрезано до {material.MAX_DESCRIPTION}" in " ".join(built.warnings)
    assert "API" not in built.user and "ключ" not in built.user.lower()
    assert "- work_format" in built.user and "площадка" in built.user
    assert "Backend" in built.user and "Весь мир" in built.user
    assert "я" * material.MAX_DESCRIPTION in built.user
    assert "я" * (material.MAX_DESCRIPTION + 1) not in built.user


def test_input_without_a_description_says_so() -> None:
    built = material.build_input(
        title="Python developer",
        source_metadata={},
        origin={},
        description="   ",
        places=PLACES,
        specializations=SPECIALIZATIONS,
    )
    assert "нет описания" in " ".join(built.warnings)
    assert "Описание отсутствует" in built.user


# --- keep_filled ---------------------------------------------------------------------------------


def test_keep_filled_keeps_llm_values_and_updates_the_previous() -> None:
    old_source = {"work_format": ["remote"], "location": ["Москва"]}
    old_origin = {"work_format": "llm", "location": "platform"}
    new_source = {"work_format": ["office"], "location": ["Москва"], "company": "Acme"}
    new_origin = {"work_format": "platform", "location": "platform", "company": "platform"}
    source, origin, previous = keep_filled(old_source, old_origin, {}, new_source, new_origin)
    assert source["work_format"] == ["remote"] and origin["work_format"] == "llm"
    assert previous == {"work_format": {"value": ["office"], "origin": "platform"}}
    # The same platform value again does not make a new «previous».
    source, origin, previous = keep_filled(
        old_source, old_origin, previous, {"work_format": ["office"]}, {"work_format": "platform"}
    )
    assert previous == {"work_format": {"value": ["office"], "origin": "platform"}}


def test_keep_filled_merges_skills() -> None:
    old_source = {"skills": [{"name": "Python"}, {"name": "Go", "extracted": True}]}
    old_origin = {"skills": "llm"}
    previous = {"skills": {"value": [{"name": "Python"}], "origin": "platform"}}
    source, origin, _ = keep_filled(
        old_source,
        old_origin,
        previous,
        {"skills": [{"name": "Python", "min_years": 3}, {"name": "Kafka"}]},
        {"skills": "platform"},
    )
    assert [s["name"] for s in source["skills"]] == ["Python", "Kafka", "Go"]
    assert source["skills"][0]["min_years"] == 3  # the platform's details win
    assert origin["skills"] == "llm"


def test_keep_filled_without_old_llm_values_changes_nothing() -> None:
    source, origin, previous = keep_filled(
        {"a": 1}, {"a": "platform"}, None, {"a": 2}, {"a": "platform"}
    )
    assert source == {"a": 2} and origin == {"a": "platform"} and previous == {}

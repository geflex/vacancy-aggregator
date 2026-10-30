from pathlib import Path

import pytest

from vacancy_aggregator.config.store import StaleConfigError
from vacancy_aggregator.domain.fields import validate_value
from vacancy_aggregator.domain.merge import Member, merge
from vacancy_aggregator.domain.vacancies import build_source_metadata
from vacancy_aggregator.extract import extract_metadata
from vacancy_aggregator.skills import NOT_SKILL, Registry, RegistryError, SkillEntry, SkillStore
from vacancy_aggregator.skills.registry import parse_registry

SEED = Path(__file__).parents[1] / "config" / "skills.yaml"

REGISTRY = parse_registry(
    {
        "skills": [
            {"name": "Python", "synonyms": ["питон"]},
            {"name": "PostgreSQL", "synonyms": ["postgres", "psql"]},
            {"name": "C#", "synonyms": [".net", "dotnet"]},
            {"name": "CI/CD", "synonyms": ["ci cd"]},
            {"name": "Kubernetes", "synonyms": ["k8s"]},
            {"name": "Kafka", "synonyms": ["apache kafka"]},
            {"name": "FastAPI", "synonyms": []},
            {"name": "Go", "synonyms": ["golang", r"/\bGo\b(?!\s+to\b)/", "/(?i)^go$/"]},
            {"name": "Machine Learning", "synonyms": ["machine  learning", "ml"]},
            {"name": "Английский язык", "synonyms": ["english"], "not_skill": True},
        ]
    }
)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Опыт C#/.NET от 3 лет", ["C#"]),
        ("CI/CD, CI  CD", ["CI/CD"]),
        (
            "Ищем Python-разработчика, стек: FastAPI, Postgres, k8s",
            ["Python", "FastAPI", "PostgreSQL", "Kubernetes"],
        ),
        ("go to market, Go to market", []),
        ("Backend (Go), golang", ["Go"]),
        ("machine\nlearning", ["Machine Learning"]),
        ("html, xml, postgresql16", []),  # not a separate word
        ("English B2", []),  # non-skills are not searched
        ("Apache Kafka и kafka", ["Kafka"]),
    ],
)
def test_find(text: str, expected: list[str]) -> None:
    assert REGISTRY.find(text) == expected


def test_canonical_and_normalize() -> None:
    assert REGISTRY.canonical(" postgres ") == "PostgreSQL"
    assert REGISTRY.canonical("GO") == "Go"  # a regex synonym, whole name
    assert REGISTRY.canonical("English") == NOT_SKILL
    assert REGISTRY.canonical("Rust") is None
    assert REGISTRY.normalize(["python", "Postgres", "PostgreSQL", "English", "Rust", "rust"]) == [
        "Python",
        "PostgreSQL",
        "Rust",
    ]
    assert Registry.empty().normalize(["Foo", "foo"]) == ["Foo"]


@pytest.mark.parametrize(
    ("data", "error"),
    [
        (
            {"skills": [{"name": "A", "synonyms": ["x"]}, {"name": "B", "synonyms": ["X"]}]},
            "«X» уже занят навыком «A»",
        ),
        ({"skills": [{"name": "A"}, {"name": "a"}]}, "навык «a» уже есть"),
        ({"skills": [{"name": "A", "synonyms": ["/(/"]}]}, "невалидная регулярка"),
        ({"skills": [{"name": " "}]}, "пустое название"),
        ({"skills": [{"name": "A", "bogus": 1}]}, "неизвестный ключ bogus"),
    ],
)
def test_validation(data: dict, error: str) -> None:
    with pytest.raises(RegistryError) as exc:
        parse_registry(data)
    assert any(error in e for e in exc.value.errors), exc.value.errors


def test_version_ignores_formatting() -> None:
    a = parse_registry({"skills": [{"name": "A", "synonyms": ["b"]}]})
    b = parse_registry({"skills": [{"name": " A", "synonyms": ["b"], "not_skill": False}]})
    c = parse_registry({"skills": [{"name": "A", "synonyms": ["b", "c"]}]})
    assert a.version == b.version != c.version


def test_seed_file_is_valid() -> None:
    store = SkillStore(SEED)
    assert store.errors == []
    assert len(store.registry.entries) > 100


def test_store_edits_keep_comments(tmp_path: Path) -> None:
    path = tmp_path / "skills.yaml"
    path.write_text(
        "# header\nskills:\n  # langs\n  - name: Python\n    synonyms: [питон]  # ru\n",
        encoding="utf-8",
    )
    store = SkillStore(path)
    version = store.version()
    store.check_version(version)
    store.add(SkillEntry("Go", ("golang",)))
    store.update("python", SkillEntry("Python", ("питон", "py")))
    text = path.read_text(encoding="utf-8")
    assert "# header" in text and "# langs" in text and "# ru" in text
    assert "synonyms: [питон, py]" in text and "synonyms: [golang]" in text
    assert [e.name for e in store.registry.entries] == ["Python", "Go"]
    with pytest.raises(StaleConfigError):
        store.check_version(version)
    with pytest.raises(RegistryError):
        store.add(SkillEntry("Golang2", ("GOLANG",)))
    store.delete("go")
    assert [e.name for e in store.registry.entries] == ["Python"]
    with pytest.raises(KeyError):
        store.delete("go")


def test_store_keeps_last_valid_registry(tmp_path: Path) -> None:
    path = tmp_path / "skills.yaml"
    store = SkillStore(path)
    assert store.registry.entries == [] and store.errors == []  # no file: empty
    store.add(SkillEntry("Python"))
    path.write_text("skills:\n  - name: Python\n  - name: python\n", encoding="utf-8")
    assert [e.name for e in store.registry.entries] == ["Python"]
    assert store.errors == ["навык «python» уже есть"]
    with pytest.raises(RegistryError):  # the file's own errors refuse edits
        store.add(SkillEntry("Go"))


def test_build_source_metadata_skills() -> None:
    text = "Нужны Kafka и Postgres; English B2"
    extracted = extract_metadata(text, registry=REGISTRY)
    assert extracted["skills"] == ["Kafka", "PostgreSQL"]
    platform = {
        "skills": [
            {"name": "python"},
            {"name": "Postgres"},
            {"name": "PostgreSQL"},
            {"name": "English"},
        ]
    }
    metadata, origin = build_source_metadata(platform, extracted, REGISTRY)
    assert metadata["skills"] == [
        {"name": "Python"},
        {"name": "PostgreSQL"},
        {"name": "Kafka", "extracted": True},
    ]
    assert origin["skills"] == "platform"
    metadata, origin = build_source_metadata({}, extracted, REGISTRY)
    assert metadata["skills"] == [{"name": "Kafka"}, {"name": "PostgreSQL"}]
    assert origin["skills"] == "extracted"


def test_extracted_skills_are_not_confirmed() -> None:
    member = Member(
        1,
        {"skills": [{"name": "Python"}, {"name": "Kafka", "extracted": True}]},
        {},
        {"skills": "platform"},
    )
    merged = merge([member], 1)
    assert merged.metadata["skills"] == [{"name": "Python"}, {"name": "Kafka"}]
    assert merged.confirmed["skills"] == [{"name": "Python"}]
    # Confirming sends the value back with the mark: it is not stored in overrides.
    assert validate_value("skills", [{"name": "Kafka", "extracted": True}]) == [{"name": "Kafka"}]


def test_mentions_every_occurrence() -> None:
    text = "Python, Go; питон и golang. English. Go to market"
    assert REGISTRY.mentions(text) == [
        ("Python", 0, 6),
        ("Go", 8, 10),
        ("Python", 12, 17),
        ("Go", 20, 26),
    ]


def test_categories() -> None:
    registry = parse_registry(
        {
            "categories": [{"name": "СУБД", "en": "Databases"}, {"name": "Брокеры"}],
            "skills": [
                {"name": "Redis", "synonyms": [], "categories": ["СУБД", "брокеры"]},
                {"name": "Jira", "synonyms": []},
            ],
        }
    )
    assert [c.name for c in registry.categories] == ["СУБД", "Брокеры"]
    assert registry.entry("redis").categories == ("СУБД", "брокеры")
    # Categories do not change what is matched: no re-extraction.
    plain = parse_registry({"skills": [{"name": "Redis"}, {"name": "Jira"}]})
    assert registry.version == plain.version
    with pytest.raises(RegistryError, match="неизвестная категория «Cloud»"):
        parse_registry({"skills": [{"name": "AWS", "categories": ["Cloud"]}]})
    with pytest.raises(RegistryError, match="категория «субд» уже есть"):
        parse_registry({"categories": [{"name": "СУБД"}, {"name": "субд"}]})


def test_store_categories(tmp_path: Path) -> None:
    from vacancy_aggregator.skills import Category

    path = tmp_path / "skills.yaml"
    path.write_text("# header\nskills:\n  - name: Redis\n    synonyms: []\n", encoding="utf-8")
    store = SkillStore(path)
    store.set_categories([Category("СУБД", "Databases"), Category("Брокеры", "Brokers")])
    store.update("Redis", SkillEntry("Redis", (), False, ("СУБД", "Брокеры")))
    text = path.read_text(encoding="utf-8")
    assert text.startswith("# header\ncategories:")
    assert "categories: [СУБД, Брокеры]" in text
    store.set_categories(
        [Category("Базы данных", "Databases")], {"СУБД": "Базы данных", "Брокеры": None}
    )
    assert store.registry.entry("Redis").categories == ("Базы данных",)
    store.set_categories([], {"Базы данных": None})
    assert store.registry.entry("Redis").categories == ()
    assert "    categories" not in path.read_text(encoding="utf-8")

"""The specializations registry (spec 012): matching titles, validation, the file."""

from pathlib import Path

import pytest

from vacancy_aggregator.domain.vacancies import build_source_metadata
from vacancy_aggregator.extract import extract_metadata
from vacancy_aggregator.skills import RegistryError
from vacancy_aggregator.specializations import (
    SpecializationEntry,
    SpecializationStore,
    parse_specializations,
)

SEED = Path(__file__).parents[1] / "config" / "specializations.yaml"


@pytest.fixture(scope="module")
def seed():
    store = SpecializationStore(SEED)
    assert store.errors == []
    return store.registry


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("Senior Data Engineer", ["Data Engineer"]),
        ("DevOps-инженер", ["DevOps/SRE"]),
        ("QA Automation Engineer (Python)", ["QA"]),
        ("Senior Backend & AI Engineer (Python)", ["Backend", "AI/ML"]),
        ("Fullstack-разработчик (Python / FastAPI / React)", ["Fullstack"]),
        ("Продуктовый аналитик", ["Data Analyst"]),
        ("Тестировщик", ["QA"]),
        ("Системный аналитик", ["Системный аналитик"]),
        ("Инженер по машинному обучению", ["AI/ML"]),
        ("Специалист по информационной безопасности", ["Security"]),
        ("Программист 1С (департамент программного обеспечения)", ["1С"]),
        # fallback: a language and «developer» — Backend, unless the title says otherwise
        ("Senior Python Developer", ["Backend"]),
        ("Python-разработчик", ["Backend"]),
        ("Golang-разработчик (Middle+ / Senior)", ["Backend"]),
        ("Стажер Разработчик (Python) [Клиринг]", ["Backend"]),
        ("Node.js Developer (Gamedev)", ["Backend"]),
        ("React-разработчик", ["Frontend"]),
        ("Python Developer (with Machine Learning knowledge)", ["AI/ML"]),
        ("Senior Embedded Python Engineer", ["Embedded"]),
        ("C++ / Python разработчик (Информационная безопасность / СКЗИ)", ["Security"]),
        ("Менеджер по продажам в онлайн-школу", []),
        ("Senior Software Engineer", []),
    ],
)
def test_seed_titles(seed, title: str, expected: list[str]) -> None:
    assert seed.find(title) == expected


def test_title_only() -> None:
    """The description does not give a specialization (spec 012 §3, acceptance 2)."""
    registry = parse_specializations(
        {"specializations": [{"name": "Data Analyst", "synonyms": ["аналитик"]}]}
    )
    found = extract_metadata(
        "Python developer\nРабота в команде с аналитиком", specializations=registry
    )
    assert "specialization" not in found
    found = extract_metadata("\n  Аналитик\nописание", specializations=registry)
    assert found["specialization"] == ["Data Analyst"]


def test_fallback_only_without_other_matches() -> None:
    registry = parse_specializations(
        {
            "specializations": [
                {"name": "Backend", "synonyms": ["бэкенд"], "fallback": ["python developer"]},
                {"name": "AI/ML", "synonyms": ["ml"]},
            ]
        }
    )
    assert registry.find("Python Developer") == ["Backend"]
    assert registry.find("Python Developer (ML)") == ["AI/ML"]
    # With regex synonyms the name is not searched, and `fallback` never searches it.
    go = parse_specializations(
        {"specializations": [{"name": "Go", "synonyms": ["/golang/"], "fallback": ["/gopher/"]}]}
    )
    assert (go.find("Go"), go.find("gopher"), go.find("golang")) == ([], ["Go"], ["Go"])
    assert registry.entries[0] == SpecializationEntry("Backend", ("бэкенд",), ("python developer",))


@pytest.mark.parametrize(
    ("data", "error"),
    [
        ({"specializations": [{"name": "A"}, {"name": "a"}]}, "специализация «a» уже есть"),
        (
            {
                "specializations": [
                    {"name": "A", "synonyms": ["x"]},
                    {"name": "B", "fallback": ["X"]},
                ]
            },
            "«X» уже занят специализацией «A»",
        ),
        ({"specializations": [{"name": "A", "fallback": ["/(/"]}]}, "невалидная регулярка"),
        ({"specializations": [{"name": "A", "not_skill": True}]}, "неизвестный ключ not_skill"),
        ({"specializations": [{"name": ""}]}, "пустое название"),
    ],
)
def test_validation(data: dict, error: str) -> None:
    with pytest.raises(RegistryError) as exc:
        parse_specializations(data)
    assert any(error in e for e in exc.value.errors), exc.value.errors


def test_version_follows_content() -> None:
    a = parse_specializations({"specializations": [{"name": "A", "synonyms": ["x"]}]})
    b = parse_specializations({"specializations": [{"name": "A", "synonyms": ["x"]}]})
    c = parse_specializations({"specializations": [{"name": "A", "fallback": ["x"]}]})
    assert a.version == b.version != c.version


def test_store_edits_keep_comments(tmp_path: Path) -> None:
    path = tmp_path / "specializations.yaml"
    path.write_text(
        "# head\nspecializations:\n  - name: QA  # testing\n    synonyms: [тестировщик]\n",
        encoding="utf-8",
    )
    store = SpecializationStore(path)
    store.add(SpecializationEntry("Backend", ("бэкенд",), ("python developer",)))
    store.update("qa", SpecializationEntry("QA", ("тестировщик", "aqa")))
    text = path.read_text(encoding="utf-8")
    assert "# head" in text and "# testing" in text
    assert "fallback: [python developer]" in text
    assert store.registry.names == ["QA", "Backend"]
    store.delete("Backend")
    assert store.registry.names == ["QA"]


def test_store_keeps_last_valid_registry(tmp_path: Path) -> None:
    path = tmp_path / "specializations.yaml"
    path.write_text("specializations:\n  - name: QA\n", encoding="utf-8")
    store = SpecializationStore(path)
    assert store.registry.names == ["QA"]
    path.write_text("specializations:\n  - name: QA\n  - name: qa\n", encoding="utf-8")
    assert store.registry.names == ["QA"]
    assert store.errors


def test_extracted_specialization_fills_empty_field() -> None:
    metadata, origin = build_source_metadata({}, {"specialization": ["Backend"]})
    assert (metadata["specialization"], origin["specialization"]) == (["Backend"], "extracted")
    metadata, origin = build_source_metadata(
        {"specialization": ["QA"]}, {"specialization": ["Backend"]}
    )
    assert (metadata["specialization"], origin["specialization"]) == (["QA"], "platform")

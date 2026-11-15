"""The language of a vacancy's text (spec 030 §4): real vacancies of the kinds in §4.4."""

from pathlib import Path

import pytest

from vacancy_aggregator.language import allowed, detect_languages, paragraphs

FIXTURES = Path(__file__).parent / "fixtures" / "language"


def text(name: str) -> str:
    return (FIXTURES / f"{name}.txt").read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("ru_terms", ["ru"]),  # Russian full of English terms is Russian
        ("en_ru_signature", ["en"]),  # a Russian line under the threshold does not count
        ("ru_en", ["ru", "en"]),  # bilingual: both, the main one first
        ("mixed_card", ["ru", "en"]),
        ("uk", ["uk"]),  # Ukrainian is not Russian
        ("pl", ["pl"]),
        ("fr_en", ["fr", "en"]),
        ("short", []),  # a title only: not determined
    ],
)
def test_detects_languages(name: str, expected: list[str]) -> None:
    assert detect_languages(text(name), 0.2) == expected


def test_min_share_leaves_the_main_language() -> None:
    # French with requirements in English (30 %): seen at 20 %, the main language only at 50 %.
    assert detect_languages(text("fr_en"), 0.5) == ["fr"]
    assert detect_languages(text("ru_en"), 0.5) == ["ru"]


def test_noise_is_not_language() -> None:
    noise = "https://example.com/vacancy/123 hr@example.com @recruiter #python +7 (999) 123-45-67"
    assert detect_languages(f"{noise}\n" * 10, 0.2) == []


def test_short_lines_join_the_next_one() -> None:
    assert paragraphs(
        "Опыт: 3 года\nГрафик: 5/2\nФормат: удалённо, полная занятость, оформление"
    ) == ["Опыт: 3 года График: 5/2 Формат: удалённо, полная занятость, оформление"]


@pytest.mark.parametrize(
    ("languages", "expected"),
    [(["pl"], False), (["pl", "en"], True), (["ru"], True), ([], True), (None, True)],
)
def test_allowed(languages: list[str] | None, expected: bool) -> None:
    assert allowed(languages, ["ru", "en"]) is expected

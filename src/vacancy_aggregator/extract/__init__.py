"""Rule-based metadata extraction from vacancy text (spec §3.5).

`text -> partial metadata`, independent of the source. Results only fill fields the platform
did not provide (see domain.vacancies.build_source_metadata).
"""

from collections.abc import Iterable
from typing import Any

from vacancy_aggregator.config.models import VacancyLanguageSettings
from vacancy_aggregator.config.store import current_language_settings
from vacancy_aggregator.extract.rules import (
    extract_company,
    extract_contacts,
    extract_employment,
    extract_english,
    extract_location,
    extract_seniority,
    extract_tags,
    extract_work_format,
)
from vacancy_aggregator.extract.salary import extract_salary
from vacancy_aggregator.language import detect_languages
from vacancy_aggregator.places import PlaceRegistry, current_places
from vacancy_aggregator.skills import Registry, current_registry
from vacancy_aggregator.specializations import SpecializationRegistry, current_specializations


def extract_metadata(
    text: str,
    *,
    ignore_usernames: Iterable[str] = (),
    registry: Registry | None = None,
    specializations: SpecializationRegistry | None = None,
    places: PlaceRegistry | None = None,
    language: VacancyLanguageSettings | None = None,
) -> dict[str, Any]:
    """`skills` are canonical names from the registry (spec 007 §3.1); default: `skills.yaml`.
    `specialization` — from the title only (spec 013 §3); default: `specializations.yaml`.
    `location` — names of the places registry (spec 022 §3.2); default: `places.yaml`.
    `language` — of the text, with the share of settings.yaml; none with `mode: off` (spec 030)."""
    registry = registry if registry is not None else current_registry()
    if specializations is None:
        specializations = current_specializations()
    places = places if places is not None else current_places()
    language = language if language is not None else current_language_settings()
    title = next((line for line in text.splitlines() if line.strip()), "")
    result: dict[str, Any] = {
        "contacts": extract_contacts(text, ignore=ignore_usernames),
        "company": extract_company(text),
        "location": extract_location(text, places),
        "work_format": extract_work_format(text),
        "english_level": extract_english(text),
        "language": (
            detect_languages(text, language.min_share) if language.mode != "off" else None
        ),
        "employment": extract_employment(text),
        "seniority": extract_seniority(title, text),
        "specialization": specializations.find(title),
        "tags": extract_tags(text),
        "skills": registry.find(text),
        **extract_salary(text),
    }
    return {k: v for k, v in result.items() if v not in (None, [], "")}


__all__ = ["extract_metadata"]

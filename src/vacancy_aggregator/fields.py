"""Normalized metadata fields (spec §5.2).

Metadata is a flat JSON object. Known fields are listed here; any other key is an "extra" field —
platform-specific (`hh.schedule`, `tg.views`) or added by hand. Flat keys keep `source || manual`
merging per field, so a manual extra never hides other platform extras.
"""

import re
from dataclasses import dataclass
from typing import Any, Literal

from vacancy_aggregator.language_names import LANGUAGE_CODES

FieldType = Literal["string", "number", "bool", "enum", "string_list", "enum_list", "skill_list"]


@dataclass(frozen=True)
class FieldSpec:
    name: str
    type: FieldType
    label: str
    # enum/enum_list: allowed values; string_list: suggestions (any value is allowed)
    values: tuple[str, ...] = ()


WORK_FORMATS = ("remote", "office", "hybrid")
EMPLOYMENT = ("full", "part", "project", "internship")
SENIORITY = ("intern", "junior", "middle", "senior", "lead")
ENGLISH_LEVELS = ("A1", "A2", "B1", "B2", "C1", "C2", "native")
SALARY_PERIODS = ("month", "year", "hour", "unit")  # unit: per task / piece (spec §5.2)
SKILL_KEYS = {"name", "min_years", "optional"}

FIELDS: dict[str, FieldSpec] = {
    f.name: f
    # The display order (spec §8.3): salary right after the experience.
    for f in [
        FieldSpec("company", "string", "Компания"),
        # The place: nodes of the places registry, derived from `location` (spec 022 §3).
        FieldSpec("place", "string_list", "Локация"),
        FieldSpec("location", "string_list", "Локация на площадке"),
        FieldSpec("work_format", "enum_list", "Формат работы", WORK_FORMATS),
        # The geography of remote work given by the platform (spec 043), not the vacancy's country.
        FieldSpec("remote_country", "string_list", "Страна удалёнки"),
        FieldSpec("employment", "enum", "Занятость", EMPLOYMENT),
        FieldSpec("experience_min", "number", "Мин. опыт, лет"),
        FieldSpec("salary_from", "number", "Зарплата от"),
        FieldSpec("salary_to", "number", "Зарплата до"),
        FieldSpec("salary_currency", "string", "Валюта"),
        FieldSpec("salary_period", "enum", "Период оплаты", SALARY_PERIODS),
        FieldSpec("salary_gross", "bool", "До вычета налогов"),
        FieldSpec("seniority", "enum", "Грейд", SENIORITY),
        FieldSpec("english_level", "enum", "Английский", ENGLISH_LEVELS),
        # The language of the text, detected (spec 030 §3), not a requirement.
        FieldSpec("language", "enum_list", "Язык вакансии", LANGUAGE_CODES),
        # Suggestions — the specializations registry (spec 013), see `/metadata/fields`.
        FieldSpec("specialization", "string_list", "Специализация"),
        FieldSpec("skills", "skill_list", "Навыки"),
        FieldSpec("tags", "string_list", "Теги"),
        FieldSpec("contacts", "string_list", "Контакты"),
    ]
}

# Overridable vacancy columns stored in manual_metadata under the same names (spec §5.3 p.5).
OVERRIDABLE_COLUMNS = ("title", "description_text")


class InvalidFieldValue(ValueError):
    pass


def validate_value(name: str, value: Any) -> Any:
    """Validate a manual value. `None` is always allowed (explicit clearing)."""
    if value is None:
        return None
    if name in OVERRIDABLE_COLUMNS:
        if not isinstance(value, str) or not value.strip():
            raise InvalidFieldValue(f"{name}: expected non-empty string")
        return value
    spec = FIELDS.get(name)
    if spec is None:  # extra field: any JSON scalar or list of scalars
        if isinstance(value, (str, int, float, bool)):
            return value
        if isinstance(value, list) and all(isinstance(v, (str, int, float, bool)) for v in value):
            return value
        raise InvalidFieldValue(f"{name}: expected scalar or list of scalars")
    match spec.type:
        case "string":
            if isinstance(value, str):
                return value
        case "number":
            if _is_number(value):
                return value
        case "bool":
            if isinstance(value, bool):
                return value
        case "enum":
            if value in spec.values:
                return value
        case "string_list":
            if isinstance(value, list) and all(isinstance(v, str) for v in value):
                return value
        case "enum_list":
            if isinstance(value, list) and all(v in spec.values for v in value):
                return value
        case "skill_list":
            # The `extracted` mark lives in source_metadata only (spec 007 §3.1): confirming
            # a value sends it back as is.
            if isinstance(value, list) and all(isinstance(v, dict) for v in value):
                value = [{k: v for k, v in s.items() if k != "extracted"} for s in value]
            if isinstance(value, list) and all(_is_skill(v) for v in value):
                return value
    expected = f"one of {spec.values}" if spec.values else spec.type
    raise InvalidFieldValue(f"{name}: expected {expected}")


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_skill(value: Any) -> bool:
    """`{name, min_years?, optional?}` (spec §5.2)."""
    return (
        isinstance(value, dict)
        and set(value) <= SKILL_KEYS
        and isinstance(value.get("name"), str)
        and bool(value["name"].strip())
        and (
            value.get("min_years") is None
            or (_is_number(value["min_years"]) and value["min_years"] >= 0)
        )
        and (value.get("optional") is None or isinstance(value["optional"], bool))
    )


def skill_list(names: Any) -> list[dict[str, Any]] | None:
    """Skill names from a platform -> `[{name}]`; None when there are none."""
    skills = [{"name": str(n).strip()} for n in names or [] if str(n).strip()]
    return list({s["name"]: s for s in skills}.values()) or None


def is_valid_field_name(name: str) -> bool:
    return bool(name) and len(name) <= 64 and name.replace(".", "").replace("_", "").isalnum()


# Checked in order: "Senior Team Lead" is a lead.
_SENIORITY = [
    ("lead", re.compile(r"\b(team\s*lead|tech\s*lead|lead|тимлид|техлид|лид)\b", re.I)),
    ("intern", re.compile(r"\b(intern|стаж[её]р\w*)\b", re.I)),
    ("junior", re.compile(r"\b(junior|младш\w+)\b", re.I)),
    ("senior", re.compile(r"\b(senior|старш\w+)\b", re.I)),
    ("middle", re.compile(r"\bmiddle\b", re.I)),
]


def seniority_from_title(title: str) -> str | None:
    for level, pattern in _SENIORITY:
        if pattern.search(title):
            return level
    return None

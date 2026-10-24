"""Normalized metadata fields (spec §5.2).

Metadata is a flat JSON object. Known fields are listed here; any other key is an "extra" field —
platform-specific (`hh.schedule`, `tg.views`) or added by hand. Flat keys keep `source || manual`
merging per field, so a manual extra never hides other platform extras.
"""

from dataclasses import dataclass
from typing import Any, Literal

FieldType = Literal["string", "number", "bool", "enum", "string_list", "enum_list"]


@dataclass(frozen=True)
class FieldSpec:
    name: str
    type: FieldType
    label: str
    values: tuple[str, ...] = ()


WORK_FORMATS = ("remote", "office", "hybrid")
EMPLOYMENT = ("full", "part", "project", "internship")
SENIORITY = ("intern", "junior", "middle", "senior", "lead")
ENGLISH_LEVELS = ("A1", "A2", "B1", "B2", "C1", "C2", "native")
SALARY_PERIODS = ("month", "year", "hour")

FIELDS: dict[str, FieldSpec] = {
    f.name: f
    for f in [
        FieldSpec("company", "string", "Компания"),
        FieldSpec("salary_from", "number", "Зарплата от"),
        FieldSpec("salary_to", "number", "Зарплата до"),
        FieldSpec("salary_currency", "string", "Валюта"),
        FieldSpec("salary_period", "enum", "Период оплаты", SALARY_PERIODS),
        FieldSpec("salary_gross", "bool", "До вычета налогов"),
        FieldSpec("location", "string_list", "Локация"),
        FieldSpec("work_format", "enum_list", "Формат работы", WORK_FORMATS),
        FieldSpec("employment", "enum", "Занятость", EMPLOYMENT),
        FieldSpec("experience", "string", "Опыт"),
        FieldSpec("seniority", "enum", "Грейд", SENIORITY),
        FieldSpec("english_level", "enum", "Английский", ENGLISH_LEVELS),
        FieldSpec("skills", "string_list", "Навыки"),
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
            if isinstance(value, (int, float)) and not isinstance(value, bool):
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
    expected = f"one of {spec.values}" if spec.values else spec.type
    raise InvalidFieldValue(f"{name}: expected {expected}")


def is_valid_field_name(name: str) -> bool:
    return bool(name) and len(name) <= 64 and name.replace(".", "").replace("_", "").isalnum()

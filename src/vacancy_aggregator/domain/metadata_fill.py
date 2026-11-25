"""Applying and resetting the hand fill's values (spec 047 §3.3, §6.4).

The model's proposals are not stored: only the fields the user confirms are written here, into
`source_metadata` with `metadata_origin = llm`. `manual_metadata` is never touched, and the field
it holds is skipped. The previous value of a field goes to `filled_previous` once — the first one,
so «вернуть исходное» returns the original value, not the previous fill.
"""

from dataclasses import dataclass
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.db.models import Vacancy
from vacancy_aggregator.domain import position_sync
from vacancy_aggregator.domain.errors import Invalid
from vacancy_aggregator.domain.remote_country import canonical as canonical_countries
from vacancy_aggregator.domain.source_metadata import LLM, apply_place
from vacancy_aggregator.fields import FIELDS, InvalidFieldValue, validate_value
from vacancy_aggregator.places import PlaceRegistry
from vacancy_aggregator.skills import NOT_SKILL, Registry
from vacancy_aggregator.skills.registry import key as skill_key
from vacancy_aggregator.specializations import SpecializationRegistry

# The fields the fill writes: the reply's schema (spec 047 §4.1).
FILL_FIELDS = frozenset(
    name
    for name in FIELDS
    if name not in {"language", "tags", "place", "title", "description_text"}
)


@dataclass(frozen=True)
class Applied:
    applied: list[str]
    skipped_manual: list[str]
    warnings: list[str]
    metadata: dict[str, Any]
    metadata_origin: dict[str, Any]
    filled_previous: dict[str, Any]


@dataclass(frozen=True)
class Reset:
    metadata: dict[str, Any]
    metadata_origin: dict[str, Any]
    filled_previous: dict[str, Any]


def _is_empty(value: Any) -> bool:
    return value is None or value == "" or value == []


def _strings(value: Any) -> list[str]:
    if not isinstance(value, list):
        raise InvalidFieldValue("ожидается список строк")
    return [str(v).strip() for v in value if str(v).strip()]


def _skills(value: Any, registry: Registry, old: Any) -> list[dict[str, Any]]:
    """Canonical skills; the ones the fill added keep the `extracted` mark (spec §4.2)."""
    if isinstance(value, list) and all(isinstance(s, dict) for s in value):
        cleaned = [{k: v for k, v in s.items() if k != "extracted"} for s in value]
        checked = validate_value("skills", cleaned)
    else:
        checked = validate_value("skills", value)
    marks = {
        skill_key(str(s.get("name", ""))): bool(s.get("extracted"))
        for s in registry.normalize_skills(old or [])
        if isinstance(s, dict)
    }
    out = []
    for skill in registry.normalize_skills(checked):
        found = marks.get(skill_key(skill["name"]))
        if found is None or found:
            skill = {**skill, "extracted": True}
        out.append(skill)
    return out


def _specializations(value: Any, registry: SpecializationRegistry) -> list[str]:
    checked = validate_value("specialization", value)
    return [
        canonical if (canonical := registry.canonical(s)) and canonical != NOT_SKILL else s
        for s in checked
    ]


def _clean(
    name: str,
    value: Any,
    *,
    registry: Registry,
    specializations: SpecializationRegistry,
    places: PlaceRegistry,
    old: Any,
) -> Any:
    if name == "skills":
        return _skills(value, registry, old)
    if name == "specialization":
        return _specializations(value, specializations)
    if name == "remote_country":
        return validate_value(name, canonical_countries(_strings(value), places))
    if name == "location":
        return validate_value(name, list(dict.fromkeys(_strings(value))))
    return validate_value(name, value)


def _work_format(source: dict[str, Any], values: dict[str, Any]) -> list[str]:
    value = values.get("work_format")
    if isinstance(value, list):
        return [v for v in value if isinstance(v, str)]
    return [v for v in source.get("work_format") or [] if isinstance(v, str)]


async def apply(
    session: AsyncSession,
    vacancy: Vacancy,
    values: dict[str, Any],
    *,
    registry: Registry,
    specializations: SpecializationRegistry,
    places: PlaceRegistry,
) -> Applied:
    """Write the confirmed values; any invalid one — 422 and nothing is written."""
    unknown = sorted(set(values) - FILL_FIELDS)
    if unknown:
        raise Invalid(f"дозаполнение не пишет поля: {', '.join(unknown)}")
    skipped = [name for name in values if name in (vacancy.manual_metadata or {})]
    source = dict(vacancy.source_metadata or {})
    origin = dict(vacancy.metadata_origin or {})
    previous = dict(vacancy.filled_previous or {})
    manual = vacancy.manual_metadata or {}
    clean: dict[str, Any] = {}
    for name, value in values.items():
        if name in skipped:
            continue
        if value is None:
            raise Invalid(f"{FIELDS[name].label}: пустое значение")
        try:
            clean[name] = _clean(
                name,
                value,
                registry=registry,
                specializations=specializations,
                places=places,
                old=source.get(name),
            )
        except InvalidFieldValue as exc:
            raise Invalid(f"{FIELDS[name].label}: {exc}") from exc

    warnings: list[str] = []
    if "remote_country" in clean:
        manual_format = manual.get("work_format")
        formats = (
            [v for v in manual_format if isinstance(v, str)]
            if isinstance(manual_format, list)
            else _work_format(source, clean)
        )
        if "remote" not in formats:
            clean.pop("remote_country")
            warnings.append(
                "Страна удалёнки: формат вакансии не включает удалённую работу — поле пропущено."
            )

    for name, value in clean.items():
        if name not in previous and not _is_empty(source.get(name)):
            previous[name] = {"value": source[name], "origin": origin.get(name)}
        source[name] = value
        origin[name] = LLM
    if "location" in clean:
        apply_place(source, origin, manual, places)

    vacancy.source_metadata = source
    vacancy.metadata_origin = origin
    vacancy.filled_previous = previous
    position_sync.touch(session, vacancy)
    await position_sync.apply(session)
    return Applied(
        applied=list(clean),
        skipped_manual=skipped,
        warnings=warnings,
        metadata=source,
        metadata_origin=origin,
        filled_previous=previous,
    )


async def reset(
    session: AsyncSession,
    vacancy: Vacancy,
    field: str,
    *,
    places: PlaceRegistry,
) -> Reset:
    """The previous value back (or the field empty), its origin with it (spec §6.4)."""
    source = dict(vacancy.source_metadata or {})
    origin = dict(vacancy.metadata_origin or {})
    previous = dict(vacancy.filled_previous or {})
    if origin.get(field) != LLM or field not in source:
        raise Invalid(f"поле «{FIELDS[field].label if field in FIELDS else field}» не дозаполнено")
    known = previous.pop(field, None)
    value = known.get("value") if isinstance(known, dict) else None
    if not _is_empty(value):
        source[field] = value
        origin[field] = (known or {}).get("origin") or "platform"
    else:
        source.pop(field, None)
        origin.pop(field, None)
    if field == "location":
        apply_place(source, origin, vacancy.manual_metadata or {}, places)
    vacancy.source_metadata = source
    vacancy.metadata_origin = origin
    vacancy.filled_previous = previous
    position_sync.touch(session, vacancy)
    await position_sync.apply(session)
    return Reset(metadata=source, metadata_origin=origin, filled_previous=previous)

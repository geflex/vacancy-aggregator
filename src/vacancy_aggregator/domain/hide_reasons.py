"""Reasons to hide a position and the employer's values they watch (spec 029 §2, §3.1).

The employer's value of a field is the one without manual edits: the platform's key, else the
value extracted from the text. Comparing them before and after a revision, both computed by
today's code, keeps our registries and parsing out of it (§4.2).
"""

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from vacancy_aggregator.config.models import HidingSettings
from vacancy_aggregator.db.models import Vacancy
from vacancy_aggregator.domain.source_metadata import apply_place, build_source_metadata
from vacancy_aggregator.extract import extract_metadata
from vacancy_aggregator.fields import ENGLISH_LEVELS
from vacancy_aggregator.vacancy import NormalizedVacancy

# The text of the vacancy: watched by «Требования» as a whole (§3.1).
TEXT = "description_text"
# The salary is compared and shown as one field (§3.1, 028 §4.1).
SALARY = "salary"
_SALARY_PARTS = ("from", "to", "currency", "period")


def _grew(old: Any, new: Any) -> bool:
    if new is None:
        return False
    if old is None:
        return True  # a value has appeared
    a = [old.get(k) for k in ("from", "to")]
    b = [new.get(k) for k in ("from", "to")]
    if (old.get("currency"), old.get("period")) != (new.get("currency"), new.get("period")):
        return True  # not comparable: counts as any change
    return any(y is not None and (x is None or y > x) for x, y in zip(a, b, strict=True))


def _less_experience(old: Any, new: Any) -> bool:
    return new is None or (old is not None and new < old)


def _lower_english(old: Any, new: Any) -> bool:
    if new is None:
        return True
    if old is None or new not in ENGLISH_LEVELS or old not in ENGLISH_LEVELS:
        return False
    return ENGLISH_LEVELS.index(new) < ENGLISH_LEVELS.index(old)


def _remote_appeared(old: Any, new: Any) -> bool:
    return "remote" in (new or []) and "remote" not in (old or [])


@dataclass(frozen=True)
class Reason:
    key: str
    label: str
    fields: tuple[str, ...]


REASONS: dict[str, Reason] = {
    r.key: r
    for r in [
        Reason("salary", "Зарплата", (SALARY,)),
        Reason("experience", "Опыт и грейд", ("experience_min", "seniority")),
        Reason("english", "Английский", ("english_level",)),
        Reason("language", "Язык вакансии", ("language",)),
        Reason("location", "Локация и формат", ("place", "work_format")),
        Reason("employment", "Занятость", ("employment",)),
        Reason("stack", "Стек", ("skills",)),
        Reason("requirements", "Требования", (TEXT,)),
        Reason("company", "Компания", ()),
        Reason("other", "Другое", ()),
    ]
}

# «Only better» per field (§3.1); a field without one counts any change.
_BETTER: dict[str, Callable[[Any, Any], bool]] = {
    SALARY: _grew,
    "experience_min": _less_experience,
    "english_level": _lower_english,
    "work_format": _remote_appeared,
}

LABELS = {
    SALARY: "Зарплата",
    "experience_min": "Мин. опыт, лет",
    "seniority": "Грейд",
    "english_level": "Английский",
    "language": "Язык вакансии",
    "place": "Локация",
    "work_format": "Формат работы",
    "employment": "Занятость",
    "skills": "Навыки",
    TEXT: "Описание",
}


def watched(reasons: Iterable[str], hiding: HidingSettings) -> dict[str, str]:
    """`{field: its reason}` of the reasons whose return is not off."""
    return {
        f: r.key
        for r in (REASONS[k] for k in reasons if k in REASONS)
        if hiding.mode_for(r.key) != "off"
        for f in r.fields
    }


def watched_reasons(hiding: HidingSettings) -> list[str]:
    """Reasons that watch something under these settings (for the recheck, §4.4)."""
    return [k for k, r in REASONS.items() if r.fields and hiding.mode_for(k) != "off"]


def _allowed_appeared(old: Any, new: Any, allowed: Sequence[str]) -> bool:
    """An allowed language appeared: translated, or a Russian version added (spec 030 §7)."""
    return any(c in allowed for c in new or []) and not any(c in allowed for c in old or [])


def improved(field: str, old: Any, new: Any, allowed_languages: Sequence[str] = ()) -> bool:
    if field == "language":
        return _allowed_appeared(old, new, allowed_languages)
    better = _BETTER.get(field)
    return better(old, new) if better is not None else True


def _empty(value: Any) -> bool:
    return value is None or value == "" or value == [] or value == {}


def field_value(metadata: Mapping[str, Any], field: str) -> Any:
    """A comparable value of a field; None when absent."""
    if field == SALARY:
        salary = {k: metadata.get(f"salary_{k}") for k in _SALARY_PARTS}
        return None if all(v is None for v in salary.values()) else salary
    value = metadata.get(field)
    if field == "skills":
        names = {s["name"] for s in value or [] if isinstance(s, dict) and s.get("name")}
        return sorted(names) or None
    if isinstance(value, list):
        return sorted(value, key=str) or None
    return None if _empty(value) else value


def employer_metadata(item: NormalizedVacancy) -> dict[str, Any]:
    """The employer's metadata of a collected or re-parsed item: as `upsert_vacancy` builds it,
    without manual edits."""
    own = [u for u in [item.metadata.get("tg.channel")] if u]
    text = f"{item.title}\n{item.description_text or ''}"
    metadata, origin = build_source_metadata(
        item.metadata, extract_metadata(text, ignore_usernames=own)
    )
    apply_place(metadata, origin, None)
    return metadata


def stored_employer_metadata(vacancy: Vacancy) -> dict[str, Any]:
    """The employer's metadata of a stored vacancy: its place may come from a manual location."""
    metadata, origin = dict(vacancy.source_metadata), dict(vacancy.metadata_origin)
    apply_place(metadata, origin, None)
    return metadata


def reason_fields(reasons: Iterable[str]) -> list[str]:
    return [f for k in reasons if k in REASONS for f in REASONS[k].fields]


def snapshot(vacancies: Iterable[Vacancy], reasons: Iterable[str]) -> dict[str, dict[str, Any]]:
    """`{vacancy_id: {field: value}}` of the reasons' fields (§3.3), whatever their return mode
    now — it may be switched on later; the text is not kept."""
    fields = [f for f in reason_fields(reasons) if f != TEXT]
    result = {}
    for v in vacancies:
        metadata = stored_employer_metadata(v)
        result[str(v.id)] = {f: field_value(metadata, f) for f in fields}
    return result

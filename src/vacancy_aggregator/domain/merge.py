"""Metadata of a position from its vacancies' metadata (spec 006 §3).

Pure functions: the members' metadata in, the position's values and a per-field account of how
each was obtained out (for the comparison screen).
"""

from dataclasses import dataclass, field
from typing import Any, Literal

from vacancy_aggregator.fields import FIELDS, OVERRIDABLE_COLUMNS
from vacancy_aggregator.places import current_places
from vacancy_aggregator.skills.registry import key as name_key

SALARY = "salary"
SALARY_KEYS = ("salary_from", "salary_to", "salary_currency", "salary_period", "salary_gross")
LIST_TYPES = ("string_list", "enum_list", "skill_list")

# Trust of a member's value (spec 006 §3.2): manual > platform > extracted.
Tier = Literal[3, 2, 1]
MANUAL, PLATFORM, EXTRACTED = 3, 2, 1

Status = Literal["same", "filled", "union", "by_trust", "differs", "conflict", "resolved", "empty"]


@dataclass(frozen=True)
class Member:
    id: int
    source_metadata: dict[str, Any]
    manual_metadata: dict[str, Any]
    metadata_origin: dict[str, Any]
    pending: bool = False  # an unconfirmed auto link (spec 004): not merged (006 §3.1)


@dataclass
class FieldMerge:
    status: Status
    value: Any  # None: no value
    values: dict[int, tuple[Any, int]] = field(default_factory=dict)  # member -> (value, tier)
    resolution: dict[str, Any] | None = None


@dataclass
class Merged:
    metadata: dict[str, Any]
    confirmed: dict[str, Any]
    fields: dict[str, FieldMerge]

    @property
    def conflicts(self) -> list[str]:
        return [k for k, f in self.fields.items() if f.status == "conflict"]


def member_of(vacancy: Any) -> Member:
    """A `db.models.Vacancy` as a member (JSON columns of a new one may still be unset)."""
    return Member(
        id=vacancy.id or 0,
        source_metadata=vacancy.source_metadata or {},
        manual_metadata=vacancy.manual_metadata or {},
        metadata_origin=vacancy.metadata_origin or {},
        pending=bool(vacancy.link_pending),
    )


def is_empty(value: Any) -> bool:
    if isinstance(value, dict):  # salary
        return all(is_empty(value.get(k)) for k in ("salary_from", "salary_to"))
    return value is None or value == "" or value == []


def normalized(value: Any) -> Any:
    """A comparable form: strings ignore case and extra spaces, lists are sets (spec 006 §3.2)."""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        return " ".join(value.split()).casefold()
    if isinstance(value, list):
        return frozenset(_item_key(v) for v in value)
    if isinstance(value, dict):
        return tuple(sorted((k, normalized(v)) for k, v in value.items() if v is not None))
    return value


def _item_key(value: Any) -> Any:
    if isinstance(value, dict):  # a skill: by name
        return normalized(value.get("name", ""))
    return normalized(value)


def field_keys(metadata: dict[str, Any]) -> set[str]:
    """Metadata keys as merged: the five salary keys are one `salary` field."""
    keys = {k for k in metadata if k not in OVERRIDABLE_COLUMNS}
    if keys & set(SALARY_KEYS):
        keys = (keys - set(SALARY_KEYS)) | {SALARY}
    return keys


def _effective(member: Member) -> dict[str, Any]:
    return {**member.source_metadata, **member.manual_metadata}


def _tier(member: Member, key: str) -> int:
    keys: tuple[str, ...] = ("salary_from", "salary_to") if key == SALARY else (key,)
    if any(k in member.manual_metadata for k in keys):
        return MANUAL
    if key == SALARY:
        keys = tuple(k for k in keys if k in member.source_metadata) or keys
    if all(member.metadata_origin.get(k) == "extracted" for k in keys):
        return EXTRACTED
    return PLATFORM


def value_of(metadata: dict[str, Any], key: str) -> Any:
    if key == SALARY:
        salary = {k: metadata[k] for k in SALARY_KEYS if metadata.get(k) is not None}
        return salary or None
    return metadata.get(key)


def _is_list(key: str, values: list[Any]) -> bool:
    spec = FIELDS.get(key)
    if spec is not None:
        return spec.type in LIST_TYPES
    return any(isinstance(v, list) for v in values)


def _union(key: str, values: list[tuple[Any, int]]) -> list[Any]:
    """In the members' order without repeats; a skill's details come from the most trusted
    member that has them (spec 006 §3.2 p.3)."""
    out: dict[Any, Any] = {}
    for value, _ in values:
        for item in value if isinstance(value, list) else [value]:
            out.setdefault(_item_key(item), item)
    if key == "skills":
        by_trust = sorted(values, key=lambda vt: -vt[1])  # stable: members' order within a tier
        for k, skill in list(out.items()):
            merged = {"name": skill["name"]}
            for attr in ("min_years", "optional"):
                for value, _ in by_trust:
                    found = next(
                        (s for s in value if _item_key(s) == k and s.get(attr) is not None), None
                    )
                    if found is not None:
                        merged[attr] = found[attr]
                        break
            out[k] = merged
    return list(out.values())


def _merge_field(key: str, members: list[Member], metadata: list[dict[str, Any]]) -> FieldMerge:
    values = {
        m.id: (value_of(md, key), _tier(m, key)) for m, md in zip(members, metadata, strict=True)
    }
    present = [(v, t) for v, t in values.values() if not is_empty(v)]
    if not present:
        return FieldMerge("empty", None, values)
    distinct = {normalized(v) for v, _ in present}
    if len(present) == 1 and len(values) > 1:
        status: Status = "filled"
    else:
        status = "same"
    if _is_list(key, [v for v, _ in present]):
        merged = _union(key, present)
        if key == "place":  # the most specific nodes (spec 022 §3.4)
            merged = current_places().reduce(merged)
        if key == "remote_country" and any(name_key(n) == name_key("Весь мир") for n in merged):
            merged = ["Весь мир"]  # it already covers every country and region (spec 043 §3.4)
        if len(distinct) > 1:
            status = "union"
        return FieldMerge(status, merged, values)
    if len(distinct) == 1:
        return FieldMerge(status, present[0][0], values)
    top = max(t for _, t in present)
    best = [v for v, t in present if t == top]
    if len({normalized(v) for v in best}) == 1:
        return FieldMerge("by_trust", best[0], values)
    if (
        key not in FIELDS and key != SALARY
    ):  # a platform's own data (tg.views, hh.address): not the position's
        return FieldMerge("differs", best[0], values)
    return FieldMerge("conflict", best[0], values)  # canonical's if it is among the best


def _flatten(key: str, value: Any, out: dict[str, Any]) -> None:
    if key == SALARY:
        for k, v in (value or {}).items():
            out[k] = v
    else:
        out[key] = value


def _resolved(
    resolution: dict[str, Any], key: str, by_id: dict[int, dict[str, Any]]
) -> tuple[bool, Any]:
    if "from" in resolution:
        source = by_id.get(resolution["from"])
        if source is None:
            return False, None
        return True, value_of(source, key)
    return True, resolution.get("value")


def _merge(
    members: list[Member],
    metadata: list[dict[str, Any]],
    resolutions: dict[str, dict[str, Any]],
    all_metadata: dict[int, dict[str, Any]],
) -> tuple[dict[str, Any], dict[str, FieldMerge]]:
    keys: set[str] = set().union(*(field_keys(md) for md in metadata)) | set(resolutions)
    fields: dict[str, FieldMerge] = {}
    out: dict[str, Any] = {}
    for key in sorted(keys):
        merged = _merge_field(key, members, metadata)
        resolution = resolutions.get(key)
        if resolution is not None:
            ok, value = _resolved(resolution, key, all_metadata)
            if ok:
                merged = FieldMerge("resolved", value, merged.values, resolution)
        fields[key] = merged
        if not is_empty(merged.value):
            _flatten(key, merged.value, out)
    return out, fields


def _confirmed_only(member: Member) -> dict[str, Any]:
    source = {
        k: v
        for k, v in member.source_metadata.items()
        if member.metadata_origin.get(k) != "extracted"
    }
    # Skills from the text added to the platform's are not confirmed; skills added by the hand
    # fill are — the user confirmed the whole list (spec 047 §6.3).
    if isinstance(source.get("skills"), list) and member.metadata_origin.get("skills") != "llm":
        source["skills"] = [s for s in source["skills"] if not s.get("extracted")] or None
    return {**source, **member.manual_metadata}


def merge(
    members: list[Member],
    canonical_id: int | None = None,
    resolutions: dict[str, dict[str, Any]] | None = None,
) -> Merged:
    """Position metadata (spec 006 §3). `members` in any order: canonical goes first, then by id;
    unconfirmed ones only take part when there are no confirmed ones (§3.1)."""
    ordered = sorted(members, key=lambda m: (m.id != canonical_id, m.id))
    taking = [m for m in ordered if not m.pending] or ordered
    resolutions = resolutions or {}
    # A resolution may take the value of any member, even an unconfirmed one.
    effective = {m.id: _effective(m) for m in ordered}
    metadata, fields = _merge(taking, [effective[m.id] for m in taking], resolutions, effective)
    for m in ordered:  # every member's value is shown, merged or not
        for key, f in fields.items():
            if m.id not in f.values:
                f.values[m.id] = (value_of(effective[m.id], key), _tier(m, key))
    confirmed, _ = _merge(taking, [_confirmed_only(m) for m in taking], resolutions, effective)
    return Merged(metadata, confirmed, fields)

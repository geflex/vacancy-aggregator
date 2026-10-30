"""Skill names inside resume documents: renaming a registry skill renames its references in the
profile and the variants' overrides (spec 009 §3.4). Pure, on plain JSON documents."""

from typing import Any

from vacancy_aggregator.skills.registry import key


def _rename_list(values: list[str], old: str, new: str) -> list[str]:
    out = [new if key(v) == key(old) else v for v in values]
    return list(dict.fromkeys(out))


def _rename_keys(values: dict[str, Any], old: str, new: str) -> dict[str, Any]:
    return {new if key(k) == key(old) else k: v for k, v in values.items()}


def rename_in_profile(doc: dict[str, Any], old: str, new: str) -> dict[str, Any]:
    doc = dict(doc)
    companies = []
    for company in doc.get("companies") or []:
        company = dict(company)
        company["stack"] = _rename_list(company.get("stack") or [], old, new)
        company["achievements"] = [
            {**a, "skills": _rename_list(a.get("skills") or [], old, new)}
            for a in company.get("achievements") or []
        ]
        companies.append(company)
    if "companies" in doc:
        doc["companies"] = companies
    for field in ("skill_order", "hidden_skills", "core_skills"):
        if field in doc:
            doc[field] = _rename_list(doc[field] or [], old, new)
    return doc


def rename_in_overrides(doc: dict[str, Any], old: str, new: str) -> dict[str, Any]:
    doc = dict(doc)
    if "companies" in doc:
        doc["companies"] = {
            cid: {**c, "stack": _rename_keys(c["stack"], old, new)} if "stack" in c else c
            for cid, c in doc["companies"].items()
        }
    for field in ("excluded_skills", "hidden_skills", "extra_skills", "core_skills"):
        if field in doc:
            doc[field] = _rename_keys(doc[field], old, new)
    if "skill_order" in doc:
        doc["skill_order"] = {c: _rename_list(v, old, new) for c, v in doc["skill_order"].items()}
    return doc

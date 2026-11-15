"""Skill names inside resume documents: renaming a registry skill renames its references in the
profile and the variants' overrides (spec 009 §3.4). Pure, on plain JSON documents."""

from typing import Any

from vacancy_aggregator.skills.registry import key


def _rename_list(values: list[str], old: str, new: str) -> list[str]:
    out = [new if key(v) == key(old) else v for v in values]
    return list(dict.fromkeys(out))


def _rename_keys(values: dict[str, Any], old: str, new: str) -> dict[str, Any]:
    return {new if key(k) == key(old) else k: v for k, v in values.items()}


def _rename_company(company: dict[str, Any], old: str, new: str) -> dict[str, Any]:
    company = dict(company)
    if "stack" in company:
        company["stack"] = _rename_keys(company["stack"], old, new)
    if "stack_order" in company:
        company["stack_order"] = _rename_list(company["stack_order"], old, new)
    return company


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
    if "core_skills" in doc:
        doc["core_skills"] = _rename_list(doc["core_skills"] or [], old, new)
    if "skill_categories" in doc:
        doc["skill_categories"] = [
            {**c, "skills": _rename_list(c.get("skills") or [], old, new)}
            for c in doc["skill_categories"] or []
        ]
    if "skill_options" in doc:
        doc["skill_options"] = _rename_keys(doc["skill_options"] or {}, old, new)
    if doc.get("directions"):  # spec 031: a direction's differences are like a variant's
        doc["directions"] = [_rename_direction(d, old, new) for d in doc["directions"]]
    return doc


def _rename_direction(direction: dict[str, Any], old: str, new: str) -> dict[str, Any]:
    renamed = rename_in_overrides(
        {
            "skills": direction.get("skill_options") or {},
            "skill_categories": direction.get("skill_categories") or {},
        },
        old,
        new,
    )
    out = dict(direction)
    if "skill_options" in out:
        out["skill_options"] = renamed["skills"]
    if "skill_categories" in out:
        out["skill_categories"] = renamed["skill_categories"]
    return out


def rename_in_overrides(doc: dict[str, Any], old: str, new: str) -> dict[str, Any]:
    doc = dict(doc)
    if "companies" in doc:
        doc["companies"] = {
            cid: _rename_company(c, old, new) for cid, c in doc["companies"].items()
        }
    for field in ("skills", "core_skills"):
        if field in doc:
            doc[field] = _rename_keys(doc[field], old, new)
    if "skill_order" in doc:
        doc["skill_order"] = {c: _rename_list(v, old, new) for c, v in doc["skill_order"].items()}
    if "skill_categories" in doc:  # spec 018 §3.8
        doc["skill_categories"] = {
            cid: {**c, "skills": _rename_keys(c["skills"], old, new)} if "skills" in c else c
            for cid, c in doc["skill_categories"].items()
        }
    return doc

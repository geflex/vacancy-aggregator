"""How a resume changes between two bases: the divergence report (spec 017 §7)."""

import difflib
from collections.abc import Callable, Iterable
from typing import Literal

from pydantic import BaseModel

from vacancy_aggregator.cv.resolve import Issue, RCompany, ResolvedCv


class Change(BaseModel):
    kind: Literal["added", "removed", "changed"]
    section: str  # «Опыт», «Образование», …
    what: str  # «Acme — достижение»
    before: str | None = None
    after: str | None = None


class Divergence(BaseModel):
    changes: list[Change]
    skills_added: list[str]
    skills_removed: list[str]
    orphans: list[str]  # overrides whose profile element is gone
    new_errors: list[str]  # the PDF will not build until they are fixed
    text_diff: str  # unified diff of the TXT output, "" if equal or unknown

    @property
    def empty(self) -> bool:
        return not (
            self.changes
            or self.skills_added
            or self.skills_removed
            or self.orphans
            or self.new_errors
            or self.text_diff
        )


def _by_id[T](items: Iterable[T], key: Callable[[T], str]) -> dict[str, T]:
    return {key(i): i for i in items}


def _items(out: list[Change], section: str, prefix: str, kind: str, old: list, new: list) -> None:
    """Projects or achievements of one company, by id."""
    before, after = _by_id(old, lambda i: i.id), _by_id(new, lambda i: i.id)
    for key, item in after.items():
        if key not in before:
            out.append(
                Change(kind="added", section=section, what=f"{prefix}{kind}", after=item.text)
            )
        elif before[key].text != item.text:
            out.append(
                Change(
                    kind="changed",
                    section=section,
                    what=f"{prefix}{kind}",
                    before=before[key].text,
                    after=item.text,
                )
            )
    for key, item in before.items():
        if key not in after:
            out.append(
                Change(kind="removed", section=section, what=f"{prefix}{kind}", before=item.text)
            )


_COMPANY_FIELDS = (
    ("name", "название"),
    ("position", "должность"),
    ("location", "локация"),
    ("dates", "даты"),
    ("page_break", "разрыв страницы"),
)


def _shown(field: str, value: object) -> str:
    return ("да" if value else "нет") if field == "page_break" else str(value)


def _order(out: list[Change], what: str, old: list, new: list) -> None:
    """The order of the items both sides have: added or removed ones are reported by ids."""
    new_ids = {i.id for i in new}
    old_ids = {i.id for i in old}
    before = [i for i in old if i.id in new_ids]
    after = [i for i in new if i.id in old_ids]
    if [i.id for i in before] != [i.id for i in after]:
        show = lambda i: i.text if hasattr(i, "text") else i.name  # noqa: E731
        out.append(
            Change(
                kind="changed",
                section="Опыт",
                what=what,
                before=", ".join(show(i) for i in before),
                after=", ".join(show(i) for i in after),
            )
        )


def _companies(out: list[Change], old: list[RCompany], new: list[RCompany]) -> None:
    section = "Опыт"
    before, after = _by_id(old, lambda c: c.id), _by_id(new, lambda c: c.id)
    for key, company in after.items():
        if key not in before:
            out.append(Change(kind="added", section=section, what=company.name, after=company.name))
            continue
        was = before[key]
        for field, label in _COMPANY_FIELDS:
            if getattr(was, field) != getattr(company, field):
                out.append(
                    Change(
                        kind="changed",
                        section=section,
                        what=f"{company.name} — {label}",
                        before=_shown(field, getattr(was, field)),
                        after=_shown(field, getattr(company, field)),
                    )
                )
        if was.stack != company.stack:
            out.append(
                Change(
                    kind="changed",
                    section=section,
                    what=f"{company.name} — стек",
                    before=", ".join(was.stack),
                    after=", ".join(company.stack),
                )
            )
        prefix = f"{company.name} — "
        _items(out, section, prefix, "проект", was.projects, company.projects)
        _items(out, section, prefix, "достижение", was.achievements, company.achievements)
        _order(out, f"{company.name} — порядок достижений", was.achievements, company.achievements)
    for key, company in before.items():
        if key not in after:
            out.append(
                Change(kind="removed", section=section, what=company.name, before=company.name)
            )


def _records[T](
    out: list[Change],
    section: str,
    old: list[T],
    new: list[T],
    key: Callable[[T], str],
    show: Callable[[T], str],
) -> None:
    before, after = _by_id(old, key), _by_id(new, key)
    for k, item in after.items():
        if k not in before:
            out.append(Change(kind="added", section=section, what=show(item), after=show(item)))
        elif show(before[k]) != show(item):
            out.append(
                Change(
                    kind="changed",
                    section=section,
                    what=show(item),
                    before=show(before[k]),
                    after=show(item),
                )
            )
    for k, item in before.items():
        if k not in after:
            out.append(Change(kind="removed", section=section, what=show(item), before=show(item)))


def _skills(cv: ResolvedCv) -> list[str]:
    seen: dict[str, None] = {}
    for group in cv.skills:
        for skill in group.skills:
            seen.setdefault(skill)
    return list(seen)


def text_diff(old: str | None, new: str | None) -> str:
    if old is None or new is None or old == new:
        return ""
    lines = difflib.unified_diff(
        old.splitlines(), new.splitlines(), "было", "стало", lineterm="", n=1
    )
    return "\n".join(lines)


def divergence(
    old: ResolvedCv,
    new: ResolvedCv,
    old_issues: list[Issue],
    new_issues: list[Issue],
    old_text: str | None = None,
    new_text: str | None = None,
) -> Divergence:
    """What changes in the resume from `old` to `new`: only what the resume shows."""
    changes: list[Change] = []
    for field, label in (("title", "заголовок"), ("about", "«О себе»"), ("location", "локация")):
        if getattr(old, field) != getattr(new, field):
            changes.append(
                Change(
                    kind="changed",
                    section="Шапка",
                    what=label,
                    before=getattr(old, field),
                    after=getattr(new, field),
                )
            )
    # TODO: use changes.extend(_regords(...)) instead of mutating `changes` inside
    _records(
        changes, "Шапка", old.contacts, new.contacts, lambda c: c.id, lambda c: f"{c.label} {c.url}"
    )
    _companies(changes, old.companies, new.companies)
    _records(
        changes,
        "Образование",
        old.education,
        new.education,
        lambda e: e.id,
        lambda e: ", ".join(x for x in (e.name, e.qualification, e.location, e.dates) if x),
    )
    _records(
        changes,
        "Языки",
        old.languages,
        new.languages,
        lambda e: e.id,
        lambda e: f"{e.name} — {e.level}",
    )
    old_skills, new_skills = _skills(old), _skills(new)
    old_refs = {(i.ref, i.message) for i in old_issues}
    orphans = [
        i.message + f" ({i.ref.removeprefix('orphan:')})"
        for i in new_issues
        if i.ref.startswith("orphan:") and (i.ref, i.message) not in old_refs
    ]
    new_errors = [
        i.message
        for i in new_issues
        if i.severity == "error"
        and not i.ref.startswith("orphan:")
        and (i.ref, i.message) not in old_refs
    ]
    return Divergence(
        changes=changes,
        skills_added=[s for s in new_skills if s not in old_skills],
        skills_removed=[s for s in old_skills if s not in new_skills],
        orphans=orphans,
        new_errors=new_errors,
        text_diff=text_diff(old_text, new_text),
    )

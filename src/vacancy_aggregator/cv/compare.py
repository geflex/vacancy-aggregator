"""Comparing two resumes side by side (spec 032): their differences and their ordered lists.

The divergence report (spec 017 §7) knows one variant over two profiles; here two variants — or a
variant and its own base — are compared, including their layout, language and order. Pure functions:
resolved resumes in, the report and the aligned lists out.
"""

from pydantic import BaseModel

from vacancy_aggregator.cv.divergence import (
    Change,
    Divergence,
    _companies,
    _order,
    _records,
    _skills,
    text_diff,
)
from vacancy_aggregator.cv.resolve import RCompany, ResolvedCv, RSkillGroup
from vacancy_aggregator.skills.registry import key

_LAYOUT_FIELDS = (
    ("template", "шаблон PDF"),
    ("markdown_template", "шаблон Markdown"),
    ("text_template", "шаблон TXT"),
    ("justify", "выравнивание"),
    ("date_format", "формат дат"),
    ("filename", "имя файла"),
    ("max_pages", "число страниц"),
    ("group_by_project", "группировка по проектам"),
)

_SECTIONS_RU = {
    "experience": "опыт",
    "education": "образование",
    "skills": "навыки",
    "languages": "языки",
}


def _shown(value: object) -> str:
    if value is None:
        return "нет"
    if isinstance(value, bool):
        return "да" if value else "нет"
    return str(value)


def _layout(out: list[Change], old: ResolvedCv, new: ResolvedCv) -> None:
    for field, label in _LAYOUT_FIELDS:
        before, after = getattr(old.layout, field), getattr(new.layout, field)
        if before != after:
            out.append(
                Change(
                    kind="changed",
                    section="Вёрстка",
                    what=label,
                    before=_shown(before),
                    after=_shown(after),
                )
            )
    for section in set(old.layout.section_breaks) | set(new.layout.section_breaks):
        before = old.layout.section_breaks.get(section, False)
        after = new.layout.section_breaks.get(section, False)
        if before != after:
            out.append(
                Change(
                    kind="changed",
                    section="Вёрстка",
                    what=f"разрыв раздела — {_SECTIONS_RU.get(section, section)}",
                    before=_shown(before),
                    after=_shown(after),
                )
            )


def _groups(out: list[Change], old: list[RSkillGroup], new: list[RSkillGroup]) -> None:
    """The names and the order of «Навыки» groups; their skills are `skills_added/removed`."""
    before = {g.category: g for g in old}
    after = {g.category: g for g in new}
    for group_key, group in after.items():
        was = before.get(group_key)
        if was is not None and was.name != group.name:
            out.append(
                Change(
                    kind="changed",
                    section="Навыки",
                    what=f"название группы «{was.name}»",
                    before=was.name,
                    after=group.name,
                )
            )
    common_old = [g for g in old if g.category in after]
    common_new = [g for g in new if g.category in before]
    if [g.category for g in common_old] != [g.category for g in common_new]:
        out.append(
            Change(
                kind="changed",
                section="Навыки",
                what="порядок групп навыков",
                before=", ".join(g.name for g in common_old),
                after=", ".join(g.name for g in common_new),
            )
        )


def resume_diff(
    old: ResolvedCv,
    new: ResolvedCv,
    old_text: str | None = None,
    new_text: str | None = None,
) -> Divergence:
    """What the right resume shows differently from the left one (spec 032 §3.2)."""
    changes: list[Change] = []
    if old.lang != new.lang:
        changes.append(
            Change(kind="changed", section="Резюме", what="язык", before=old.lang, after=new.lang)
        )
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
    _records(
        changes,
        "Шапка",
        old.contacts,
        new.contacts,
        lambda c: c.id,
        lambda c: f"{c.label} {c.url}",
    )
    _order(changes, "порядок компаний", old.companies, new.companies)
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
    _groups(changes, old.skills, new.skills)
    old_skills, new_skills = _skills(old), _skills(new)
    _layout(changes, old, new)
    return Divergence(
        changes=changes,
        skills_added=[s for s in new_skills if s not in old_skills],
        skills_removed=[s for s in old_skills if s not in new_skills],
        orphans=[],
        new_errors=[],
        text_diff=text_diff(old_text, new_text),
    )


# --- ordered lists (spec 032 §3.4) ----------------------------------------------------------------


class ListItem(BaseModel):
    key: str  # an element id or a canonical skill key; the same on both sides
    text: str  # as this side shows it
    changed: bool = False  # the same element looks different on the other side


class ListRow(BaseModel):
    key: str
    left: ListItem | None = None
    right: ListItem | None = None
    children: list["OrderedList"] = []  # a company's stack and achievements, a group's skills


class OrderedList(BaseModel):
    key: str
    label: str
    order_changed: bool = False  # the relative order of the common elements differs
    rows: list[ListRow] = []  # aligned: the common element is one row
    left: list[ListItem] = []  # each side in its own order, for «как есть» and the lines
    right: list[ListItem] = []


OrderedList.model_rebuild()


def _company_item(company: RCompany) -> ListItem:
    parts = (company.name, company.position, company.dates)
    return ListItem(key=company.id, text=" · ".join(p for p in parts if p))


def _achievement_items(company: RCompany | None) -> list[ListItem]:
    if company is None:
        return []
    return [ListItem(key=a.id, text=a.text) for a in company.achievements]


def _stack_items(company: RCompany | None) -> list[ListItem]:
    if company is None:
        return []
    names = company.stack_names or company.stack
    return [
        ListItem(key=key(name), text=shown)
        for name, shown in zip(names, company.stack, strict=False)
    ]


def _group_items(cv: ResolvedCv) -> list[ListItem]:
    return [ListItem(key=g.category, text=g.name) for g in cv.skills]


def _skill_items(group: RSkillGroup | None) -> list[ListItem]:
    if group is None:
        return []
    names = group.names or group.skills
    return [
        ListItem(key=key(name), text=shown)
        for name, shown in zip(names, group.skills, strict=False)
    ]


def _rows(left: list[ListItem], right: list[ListItem]) -> list[ListRow]:
    """Left order first; a right-only element goes after the one before it in its own order."""
    left_index = {i.key: i for i in left}
    right_index = {i.key: i for i in right}
    attached: dict[str, list[ListItem]] = {}
    head: list[ListItem] = []
    pending: list[ListItem] = []
    anchor: str | None = None
    for item in right:
        if item.key in left_index:
            if anchor is None:
                head.extend(pending)
            else:
                attached.setdefault(anchor, []).extend(pending)
            pending = []
            anchor = item.key
        else:
            pending.append(item)
    if pending:
        if anchor is None:
            head.extend(pending)  # no common element: the right side follows the left one
        else:
            attached.setdefault(anchor, []).extend(pending)
    rows = [ListRow(key=i.key, right=i) for i in head]
    for item in left:
        rows.append(ListRow(key=item.key, left=item, right=right_index.get(item.key)))
        rows.extend(ListRow(key=i.key, right=i) for i in attached.get(item.key, []))
    return rows


def ordered(
    list_key: str,
    label: str,
    left: list[ListItem],
    right: list[ListItem],
    children: dict[str, list["OrderedList"]] | None = None,
) -> OrderedList:
    """One ordered list of two resumes; `children` — nested lists by row key (spec 032 §3.4)."""
    left_index = {i.key: i for i in left}
    right_index = {i.key: i for i in right}
    for common in set(left_index) & set(right_index):
        if left_index[common].text != right_index[common].text:
            left_index[common].changed = True
            right_index[common].changed = True
    common_left = [i.key for i in left if i.key in right_index]
    common_right = [i.key for i in right if i.key in left_index]
    rows = _rows(left, right)
    for row in rows:
        row.children = (children or {}).get(row.key, [])
    return OrderedList(
        key=list_key,
        label=label,
        order_changed=common_left != common_right,
        rows=rows,
        left=left,
        right=right,
    )


def ordered_lists(left: ResolvedCv, right: ResolvedCv) -> list[OrderedList]:
    """The lists whose order a variant can change, with the nested ones (spec 032 §3.4)."""
    left_companies = {c.id: c for c in left.companies}
    right_companies = {c.id: c for c in right.companies}
    company_children: dict[str, list[OrderedList]] = {}
    for company_id in set(left_companies) | set(right_companies):
        lc, rc = left_companies.get(company_id), right_companies.get(company_id)
        company_children[company_id] = [
            ordered(f"stack:{company_id}", "Стек", _stack_items(lc), _stack_items(rc)),
            ordered(
                f"achievements:{company_id}",
                "Достижения",
                _achievement_items(lc),
                _achievement_items(rc),
            ),
        ]
    left_groups = {g.category: g for g in left.skills}
    right_groups = {g.category: g for g in right.skills}
    group_children: dict[str, list[OrderedList]] = {}
    for group_key in set(left_groups) | set(right_groups):
        lg, rg = left_groups.get(group_key), right_groups.get(group_key)
        group_children[group_key] = [
            ordered(f"skills:{group_key}", "Навыки группы", _skill_items(lg), _skill_items(rg))
        ]
    return [
        ordered(
            "companies",
            "Опыт",
            [_company_item(c) for c in left.companies],
            [_company_item(c) for c in right.companies],
            children=company_children,
        ),
        ordered(
            "groups", "Навыки", _group_items(left), _group_items(right), children=group_children
        ),
    ]

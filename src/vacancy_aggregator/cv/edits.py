"""The summary of a variant's own edits (spec 009 §4.5): how many and of what kind, by section.

An edit is one entry of the variant's own overrides — one setting of one element. The language is
the variant's parameter, not an edit. Spec 032 §3.3 needs the same edits by element and with their
origin (own or inherited), so `details`/`effective` walk the overrides once more, naming elements.
"""

import json
from collections.abc import Callable
from typing import Any

from pydantic import BaseModel, Field

from vacancy_aggregator.cv.model import (
    MAIN_WORDING,
    Achievement,
    Overrides,
    Profile,
    SkillOptions,
    Text,
)
from vacancy_aggregator.cv.resolve import (
    DEFAULT_FILENAME,
    DEFAULT_MARKDOWN_TEMPLATE,
    DEFAULT_TEMPLATE,
    DEFAULT_TEXT_TEMPLATE,
)
from vacancy_aggregator.skills.registry import key

# Sections in the resume's and the editor's order, the kinds — in the order of the spec's table.
# A kind in `_SINGLE` holds at most one edit: shown without a number.
_SECTIONS: dict[str, list[str]] = {
    "заголовок": [],
    "о себе": [],
    "компании": ["скрыто", "показано", "порядок", "должность", "разрыв страницы"],
    "проекты": ["показ проектов", "скрыто", "показано"],
    "достижения": ["скрыто", "показано", "текст", "формулировка", "порядок"],
    "стеки компаний": ["скрыто", "показано", "добавлено", "порядок"],
    "настройки навыков": [
        "исключено",
        "включено",
        "скрыто в навыках",
        "показано в навыках",
        "скрыто в стеках",
        "показано в стеках",
        "псевдоним",
    ],
    "навыки без упоминания": ["отмечено", "снято"],
    "группы навыков": ["скрыто", "показано", "добавлено", "название", "порядок"],
    "навыки в группах": ["добавлено", "скрыто", "порядок"],
    "образование": ["скрыто", "показано"],
    "языки": ["скрыто", "показано", "уровень"],
    "контакты": ["скрыто", "показано"],
    "вёрстка": [
        "шаблон PDF",
        "шаблон Markdown",
        "шаблон TXT",
        "группировка по проектам",
        "выравнивание",
        "формат дат",
        "имя файла",
        "число страниц",
        "разрывы разделов",
    ],
}
_SINGLE = {
    ("компании", "порядок"),
    ("группы навыков", "порядок"),
} | {("вёрстка", k) for k in _SECTIONS["вёрстка"] if k != "разрывы разделов"}

_LAYOUT = {
    "template": "шаблон PDF",
    "markdown_template": "шаблон Markdown",
    "text_template": "шаблон TXT",
    "group_by_project": "группировка по проектам",
    "justify": "выравнивание",
    "date_format": "формат дат",
    "filename": "имя файла",
    "max_pages": "число страниц",
}

# SkillOptions field → (kind when True, kind when False); alias — «псевдоним» either way.
_OPTIONS = {
    "exclude": ("исключено", "включено"),
    "hide_in_skills": ("скрыто в навыках", "показано в навыках"),
    "hide_in_stacks": ("скрыто в стеках", "показано в стеках"),
}


class Edits(BaseModel):
    count: int = 0
    summary: list[str] = []  # a section per line: «достижения: скрыто 2, порядок 1»
    items: list["EditItem"] = []  # spec 032 §3.3: by element; empty for the badge


class EditItem(BaseModel):
    """One edit of one element: what a variant's overrides change, and where (spec 032 §3.3)."""

    section: str
    kind: str
    element: str  # the company's name, an achievement's text, a skill, a setting's caption
    ref: str  # the place and the kind: `companies.acme.achievements.a1.include`
    before: str | None = None
    after: str | None = None
    own: bool = True  # false: inherited from a parent or a snapshot
    shared: bool = False  # the same edit with the same value on both compared sides
    value: str = Field(default="", exclude=True)  # what `shared` compares; not sent


Edits.model_rebuild()


def summarize(own: dict[str, Any], profile: Profile) -> Edits:
    """The variant's own overrides `own` over a base built on `profile`."""
    o = Overrides.model_validate(own)
    counts: dict[tuple[str, str], int] = {}

    def add(section: str, kind: str = "", n: int = 1) -> None:
        if n:
            counts[(section, kind)] = counts.get((section, kind), 0) + n

    def include(section: str, value: bool | None) -> None:
        if value is not None:
            add(section, "показано" if value else "скрыто")

    if o.title is not None:
        add("заголовок")
    if o.about is not None:
        add("о себе")
    if o.company_order is not None:
        add("компании", "порядок")
    stacks = {c.id: {s.casefold() for s in c.stack} for c in profile.companies}
    for company_id, c in (o.companies or {}).items():
        include("компании", c.include)
        if c.position is not None or c.position_text is not None:  # one choice (spec 031 §4.2)
            add("компании", "должность")
        if c.page_break is not None:
            add("компании", "разрыв страницы")
        if c.show_projects is not None:
            add("проекты", "показ проектов")
        for p in (c.projects or {}).values():
            include("проекты", p.include)
        for a in (c.achievements or {}).values():
            include("достижения", a.include)
            if a.text is not None:
                add("достижения", "текст")
            if a.wording is not None:
                add("достижения", "формулировка")
        if c.achievement_order is not None:
            add("достижения", "порядок")
        for skill, on in (c.stack or {}).items():
            in_profile = skill.casefold() in stacks.get(company_id, set())
            add("стеки компаний", ("показано" if in_profile else "добавлено") if on else "скрыто")
        if c.stack_order is not None:
            add("стеки компаний", "порядок")
    for options in (o.skills or {}).values():
        _skill_options(options, add)
    for on in (o.core_skills or {}).values():
        add("навыки без упоминания", "отмечено" if on else "снято")
    for _ in o.skill_order or {}:
        add("навыки в группах", "порядок")
    groups = {c.id for c in profile.skill_categories}
    for group_id, g in (o.skill_categories or {}).items():
        if group_id not in groups:
            add("группы навыков", "добавлено")
        else:
            include("группы навыков", g.include)
            if g.name is not None:
                add("группы навыков", "название")
        for on in (g.skills or {}).values():
            add("навыки в группах", "добавлено" if on else "скрыто")
    if o.category_order is not None:
        add("группы навыков", "порядок")
    for e in (o.education or {}).values():
        include("образование", e.include)
    for lang in (o.languages or {}).values():
        include("языки", lang.include)
        if lang.level is not None:
            add("языки", "уровень")
    for contact in (o.contacts or {}).values():
        include("контакты", contact.include)
    if o.layout is not None:
        layout = o.layout.model_dump(exclude_none=True)
        for key, kind in _LAYOUT.items():
            if key in layout:
                add("вёрстка", kind)
        add("вёрстка", "разрывы разделов", len(layout.get("section_breaks") or {}))

    summary = []
    for section, kinds in _SECTIONS.items():
        if not kinds:
            if counts.get((section, "")):
                summary.append(section)
            continue
        parts = [
            kind if (section, kind) in _SINGLE else f"{kind} {counts[(section, kind)]}"
            for kind in kinds
            if counts.get((section, kind))
        ]
        if parts:
            summary.append(f"{section}: {', '.join(parts)}")
    return Edits(count=sum(counts.values()), summary=summary)


def _skill_options(options: SkillOptions, add: Callable[[str, str], None]) -> None:
    for field, (on, off) in _OPTIONS.items():
        value = getattr(options, field)
        if value is not None:
            add("настройки навыков", on if value else off)
    if options.alias is not None:
        add("настройки навыков", "псевдоним")


# --- by element, with origin (spec 032 §3.3) ------------------------------------------------------

_LAYOUT_DEFAULTS: dict[str, Any] = {
    "template": DEFAULT_TEMPLATE,
    "markdown_template": DEFAULT_MARKDOWN_TEMPLATE,
    "text_template": DEFAULT_TEXT_TEMPLATE,
    "group_by_project": False,
    "justify": True,
    "date_format": "YYYY.MM",
    "filename": DEFAULT_FILENAME,
    "max_pages": None,
}

_SECTIONS_RU = {
    "experience": "опыт",
    "education": "образование",
    "skills": "навыки",
    "languages": "языки",
}


def _plain(text: Text | None) -> str:
    return (text.ru or text.en or "") if text is not None else ""


def _short(text: str, limit: int = 60) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _norm(value: Any) -> str:
    if isinstance(value, Text):
        value = value.model_dump(exclude_none=True)
    return json.dumps(value, sort_keys=True, ensure_ascii=False, default=str)


def _yes(value: bool) -> str:
    return "да" if value else "нет"


def _show_layout(field: str, value: Any) -> str:
    if value is None:
        return "нет"
    if isinstance(value, bool):
        return _yes(value)
    return str(value)


def _category_name(profile: Profile, category_id: str) -> str:
    category = next((c for c in profile.skill_categories if c.id == category_id), None)
    return _short(_plain(category.name)) if category else category_id


def _achievement_text(achievement: Achievement) -> str:
    return _short(_plain(achievement.text))


def _wording_label(achievement: Achievement, chosen: str | None) -> str:
    if chosen is None or chosen == MAIN_WORDING:
        return "Основная"
    found = next((w for w in achievement.wordings if w.id == chosen), None)
    if found is None:
        return chosen
    return found.label or _short(_plain(found.text))


def details(own: dict[str, Any], profile: Profile) -> list[EditItem]:
    """The overrides `own` by element, in the resume's order; `before` is the profile's value."""
    o = Overrides.model_validate(own)
    out: list[EditItem] = []
    companies = {c.id: c for c in profile.companies}
    categories = {c.id: c for c in profile.skill_categories}
    educations = {e.id: e for e in profile.education}
    languages = {x.id: x for x in profile.languages}
    contacts = {c.id: c for c in profile.contacts}
    options = {key(k): v for k, v in profile.skill_options.items()}
    core = {key(s) for s in profile.core_skills}

    def add(
        section: str,
        kind: str,
        element: str,
        ref: str,
        before: str | None = None,
        after: str | None = None,
        value: Any = None,
    ) -> None:
        out.append(
            EditItem(
                section=section,
                kind=kind,
                element=element,
                ref=ref,
                before=before,
                after=after,
                value=_norm(after if value is None else value),
            )
        )

    if o.title is not None:
        add(
            "заголовок",
            "",
            "заголовок",
            "title",
            _short(_plain(profile.title)),
            _short(_plain(o.title)),
            o.title.model_dump(exclude_none=True),
        )
    if o.about is not None:
        add(
            "о себе",
            "",
            "о себе",
            "about",
            _short(_plain(profile.about)),
            _short(_plain(o.about)),
            o.about.model_dump(exclude_none=True),
        )
    if o.company_order is not None:
        add(
            "компании",
            "порядок",
            "компании",
            "companies.order",
            ", ".join(c.name for c in profile.companies),
            ", ".join(companies[i].name for i in o.company_order if i in companies),
            o.company_order,
        )
    for company_id, c in (o.companies or {}).items():
        company = companies.get(company_id)
        name = company.name if company else company_id
        prefix = f"companies.{company_id}"
        if c.include is not None:
            add(
                "компании",
                "показано" if c.include else "скрыто",
                name,
                f"{prefix}.include",
                "скрыто" if company and company.off_by_default else "показано",
                "показано" if c.include else "скрыто",
                c.include,
            )
        if c.position is not None or c.position_text is not None:
            default = (
                _short(_plain(company.positions[0].title))
                if company and company.positions
                else None
            )
            if c.position_text is not None:
                after: str | None = _short(_plain(c.position_text))
                value: Any = {"position_text": c.position_text.model_dump(exclude_none=True)}
            else:
                chosen = (
                    next((p for p in company.positions if p.id == c.position), None)
                    if company
                    else None
                )
                after = _short(_plain(chosen.title)) if chosen else c.position
                value = {"position": c.position}
            add("компании", "должность", name, f"{prefix}.position", default, after, value)
        if c.page_break is not None:
            add(
                "компании",
                "разрыв страницы",
                name,
                f"{prefix}.page_break",
                "нет",
                _yes(c.page_break),
                c.page_break,
            )
        if c.show_projects is not None:
            add(
                "проекты",
                "показ проектов",
                name,
                f"{prefix}.show_projects",
                "показано",
                "показано" if c.show_projects else "скрыто",
                c.show_projects,
            )
        for project_id, p in (c.projects or {}).items():
            project = (
                next((x for x in company.projects if x.id == project_id), None) if company else None
            )
            element = _short(_plain(project.text)) if project else project_id
            if p.include is not None:
                add(
                    "проекты",
                    "показано" if p.include else "скрыто",
                    element,
                    f"{prefix}.projects.{project_id}.include",
                    "скрыто" if project and project.off_by_default else "показано",
                    "показано" if p.include else "скрыто",
                    p.include,
                )
        for achievement_id, a in (c.achievements or {}).items():
            achievement = (
                next((x for x in company.achievements if x.id == achievement_id), None)
                if company
                else None
            )
            element = _achievement_text(achievement) if achievement else achievement_id
            aref = f"{prefix}.achievements.{achievement_id}"
            if a.include is not None:
                add(
                    "достижения",
                    "показано" if a.include else "скрыто",
                    element,
                    f"{aref}.include",
                    "скрыто" if achievement and achievement.off_by_default else "показано",
                    "показано" if a.include else "скрыто",
                    a.include,
                )
            if a.text is not None:
                add(
                    "достижения",
                    "текст",
                    element,
                    f"{aref}.text",
                    _achievement_text(achievement) if achievement else None,
                    _short(_plain(a.text)),
                    a.text.model_dump(exclude_none=True),
                )
            if a.wording is not None:
                add(
                    "достижения",
                    "формулировка",
                    element,
                    f"{aref}.wording",
                    "Основная",
                    _wording_label(achievement, a.wording) if achievement else a.wording,
                    a.wording,
                )
        if c.achievement_order is not None:
            order = {x.id: x for x in company.achievements} if company else {}
            add(
                "достижения",
                "порядок",
                name,
                f"{prefix}.achievement_order",
                ", ".join(_achievement_text(a) for a in company.achievements) if company else "",
                ", ".join(_achievement_text(order[i]) for i in c.achievement_order if i in order),
                c.achievement_order,
            )
        if c.stack:
            profile_stack = {key(s) for s in company.stack} if company else set()
            for skill, on in c.stack.items():
                in_profile = key(skill) in profile_stack
                add(
                    "стеки компаний",
                    ("показано" if in_profile else "добавлено") if on else "скрыто",
                    skill,
                    f"{prefix}.stack.{key(skill)}",
                    "показано" if in_profile else "нет",
                    ("показано" if in_profile else "добавлено") if on else "скрыто",
                    on,
                )
        if c.stack_order is not None:
            add(
                "стеки компаний",
                "порядок",
                name,
                f"{prefix}.stack_order",
                ", ".join(company.stack) if company else "",
                ", ".join(c.stack_order),
                c.stack_order,
            )
    for skill, opt in (o.skills or {}).items():
        k = key(skill)
        inherited = options.get(k) or SkillOptions()
        for field, (on_kind, off_kind) in _OPTIONS.items():
            value = getattr(opt, field)
            if value is None:
                continue
            inherited_on = bool(getattr(inherited, field))
            add(
                "настройки навыков",
                on_kind if value else off_kind,
                skill,
                f"skills.{k}.{field}",
                on_kind if inherited_on else off_kind,
                on_kind if value else off_kind,
                value,
            )
        if opt.alias is not None:
            add(
                "настройки навыков",
                "псевдоним",
                skill,
                f"skills.{k}.alias",
                skill,
                opt.alias or skill,
                opt.alias,
            )
    for skill, on in (o.core_skills or {}).items():
        k = key(skill)
        was = k in core
        add(
            "навыки без упоминания",
            "отмечено" if on else "снято",
            skill,
            f"core_skills.{k}",
            "отмечено" if was else "снято",
            "отмечено" if on else "снято",
            on,
        )
    for group_id, ids in (o.skill_order or {}).items():
        add(
            "навыки в группах",
            "порядок",
            _category_name(profile, group_id),
            f"skill_order.{group_id}",
            None,
            ", ".join(ids),
            ids,
        )
    for group_id, g in (o.skill_categories or {}).items():
        category = categories.get(group_id)
        name = _short(_plain(g.name)) if g.name is not None else _category_name(profile, group_id)
        gref = f"skill_categories.{group_id}"
        if category is None:
            add("группы навыков", "добавлено", name, f"{gref}.add", None, name, group_id)
        elif g.include is not None:
            add(
                "группы навыков",
                "показано" if g.include else "скрыто",
                name,
                f"{gref}.include",
                "скрыто" if category.off_by_default else "показано",
                "показано" if g.include else "скрыто",
                g.include,
            )
        if g.name is not None and category is not None:
            add(
                "группы навыков",
                "название",
                name,
                f"{gref}.name",
                _short(_plain(category.name)),
                _short(_plain(g.name)),
                g.name.model_dump(exclude_none=True),
            )
        for skill, on in (g.skills or {}).items():
            add(
                "навыки в группах",
                "добавлено" if on else "скрыто",
                skill,
                f"{gref}.skills.{key(skill)}",
                "скрыто" if on else "показано",
                "добавлено" if on else "скрыто",
                on,
            )
    if o.category_order is not None:
        add(
            "группы навыков",
            "порядок",
            "группы",
            "skill_categories.order",
            ", ".join(_category_name(profile, c.id) for c in profile.skill_categories),
            ", ".join(_category_name(profile, i) for i in o.category_order),
            o.category_order,
        )
    for item_id, edu_override in (o.education or {}).items():
        education = educations.get(item_id)
        element = _short(_plain(education.name)) if education else item_id
        if edu_override.include is not None:
            add(
                "образование",
                "показано" if edu_override.include else "скрыто",
                element,
                f"education.{item_id}.include",
                "скрыто" if education and education.off_by_default else "показано",
                "показано" if edu_override.include else "скрыто",
                edu_override.include,
            )
    for item_id, lang_override in (o.languages or {}).items():
        language = languages.get(item_id)
        element = _short(_plain(language.name)) if language else item_id
        if lang_override.include is not None:
            add(
                "языки",
                "показано" if lang_override.include else "скрыто",
                element,
                f"languages.{item_id}.include",
                "скрыто" if language and language.off_by_default else "показано",
                "показано" if lang_override.include else "скрыто",
                lang_override.include,
            )
        if lang_override.level is not None:
            add(
                "языки",
                "уровень",
                element,
                f"languages.{item_id}.level",
                _short(_plain(language.level)) if language else None,
                _short(_plain(lang_override.level)),
                lang_override.level.model_dump(exclude_none=True),
            )
    for item_id, contact_override in (o.contacts or {}).items():
        contact = contacts.get(item_id)
        element = contact.label if contact else item_id
        if contact_override.include is not None:
            add(
                "контакты",
                "показано" if contact_override.include else "скрыто",
                element,
                f"contacts.{item_id}.include",
                "скрыто" if contact and contact.off_by_default else "показано",
                "показано" if contact_override.include else "скрыто",
                contact_override.include,
            )
    if o.layout is not None:
        layout = o.layout.model_dump(exclude_none=True)
        for field, kind in _LAYOUT.items():
            if field in layout:
                raw = getattr(o.layout, field)
                add(
                    "вёрстка",
                    kind,
                    kind,
                    f"layout.{field}",
                    _show_layout(field, _LAYOUT_DEFAULTS[field]),
                    _show_layout(field, raw),
                    raw,
                )
        for section, on in (o.layout.section_breaks or {}).items():
            add(
                "вёрстка",
                "разрывы разделов",
                _SECTIONS_RU.get(section, section),
                f"layout.section_breaks.{section}",
                "нет",
                _yes(on),
                on,
            )
    return out


def effective(
    merged: dict[str, Any], own: dict[str, Any], inherited: dict[str, Any], profile: Profile
) -> list[EditItem]:
    """The merged overrides by element, each marked own or inherited; `before` is what the parent
    gave, else the profile's value (spec 032 §3.3). Overrides the child replaced are not shown."""
    items = details(merged, profile)
    own_refs = {i.ref for i in details(own, profile)}
    inherited_by_ref = {i.ref: i for i in details(inherited, profile)}
    for item in items:
        item.own = item.ref in own_refs
        previous = inherited_by_ref.get(item.ref)
        if previous is not None and previous.after is not None:
            item.before = previous.after
    return items


def mark_shared(left: list[EditItem], right: list[EditItem]) -> None:
    left_keys = {(i.ref, i.value) for i in left}
    right_keys = {(i.ref, i.value) for i in right}
    for item in left:
        item.shared = (item.ref, item.value) in right_keys
    for item in right:
        item.shared = (item.ref, item.value) in left_keys


def from_items(items: list[EditItem]) -> Edits:
    """The summary of 009 §4.5 for a list of element edits."""
    counts: dict[tuple[str, str], int] = {}
    for item in items:
        counts[(item.section, item.kind)] = counts.get((item.section, item.kind), 0) + 1
    summary = []
    for section, kinds in _SECTIONS.items():
        if not kinds:
            if counts.get((section, "")):
                summary.append(section)
            continue
        parts = [
            kind if (section, kind) in _SINGLE else f"{kind} {counts[(section, kind)]}"
            for kind in kinds
            if counts.get((section, kind))
        ]
        if parts:
            summary.append(f"{section}: {', '.join(parts)}")
    return Edits(count=len(items), summary=summary, items=items)

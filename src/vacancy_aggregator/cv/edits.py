"""The summary of a variant's own edits (spec 009 §4.5): how many and of what kind, by section.

An edit is one entry of the variant's own overrides — one setting of one element. The language is
the variant's parameter, not an edit.
"""

from collections.abc import Callable
from typing import Any

from pydantic import BaseModel

from vacancy_aggregator.cv.model import Overrides, Profile, SkillOptions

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
    ("проекты", "показ проектов"),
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
    if o.show_projects is not None:
        add("проекты", "показ проектов")
    if o.company_order is not None:
        add("компании", "порядок")
    stacks = {c.id: {s.casefold() for s in c.stack} for c in profile.companies}
    for company_id, c in (o.companies or {}).items():
        include("компании", c.include)
        if c.position is not None or c.position_text is not None:  # one choice (spec 031 §4.2)
            add("компании", "должность")
        if c.page_break is not None:
            add("компании", "разрыв страницы")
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

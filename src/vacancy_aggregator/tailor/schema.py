"""The model's reply and the adaptation's suggestions (spec 037 §3, §4.2).

The model fills a flat tool-call schema: the kind says which ids and fields matter. The checker
(`material.validate`) turns a raw suggestion into a `Suggestion` with what is shown to the user:
its section and caption, the element, «было → стало» and the overrides value to write.
"""

from typing import Any, Literal

from pydantic import BaseModel, Field

type SuggestionKind = Literal[
    "title",
    "about",
    "company_hide",
    "company_show",
    "position",
    "stack",
    "achievement_text",
    "achievement_wording",
    "achievement_hide",
    "achievement_show",
    "achievement_order",
    "skill_hide",
    "skill_show",
    "skill_order",
    "group_name",
    "group_hide",
    "group_show",
    "group_skills",
    "group_order",
    "group_new",
    "group_delete",
]

KINDS: tuple[SuggestionKind, ...] = (
    "title",
    "about",
    "company_hide",
    "company_show",
    "position",
    "stack",
    "achievement_text",
    "achievement_wording",
    "achievement_hide",
    "achievement_show",
    "achievement_order",
    "skill_hide",
    "skill_show",
    "skill_order",
    "group_name",
    "group_hide",
    "group_show",
    "group_skills",
    "group_order",
    "group_new",
    "group_delete",
)

# The three blocks of the page (spec 037 §5.1).
SECTION_HEAD = "Заголовок и «О себе»"
SECTION_EXPERIENCE = "Опыт"
SECTION_SKILLS = "Навыки"

SECTIONS: dict[str, str] = {
    "title": SECTION_HEAD,
    "about": SECTION_HEAD,
    "company_hide": SECTION_EXPERIENCE,
    "company_show": SECTION_EXPERIENCE,
    "position": SECTION_EXPERIENCE,
    "stack": SECTION_EXPERIENCE,
    "achievement_text": SECTION_EXPERIENCE,
    "achievement_wording": SECTION_EXPERIENCE,
    "achievement_hide": SECTION_EXPERIENCE,
    "achievement_show": SECTION_EXPERIENCE,
    "achievement_order": SECTION_EXPERIENCE,
    "skill_hide": SECTION_SKILLS,
    "skill_show": SECTION_SKILLS,
    "skill_order": SECTION_SKILLS,
    "group_name": SECTION_SKILLS,
    "group_hide": SECTION_SKILLS,
    "group_show": SECTION_SKILLS,
    "group_skills": SECTION_SKILLS,
    "group_order": SECTION_SKILLS,
    "group_new": SECTION_SKILLS,
    "group_delete": SECTION_SKILLS,
}

# What the kind does, in the user's words (the row's caption under the element).
TARGETS: dict[str, str] = {
    "title": "Переписать заголовок",
    "about": "Переписать «О себе»",
    "company_hide": "Скрыть компанию",
    "company_show": "Показать компанию",
    "position": "Сменить должность",
    "stack": "Поправить стек",
    "achievement_text": "Переписать достижение",
    "achievement_wording": "Выбрать формулировку",
    "achievement_hide": "Скрыть достижение",
    "achievement_show": "Показать достижение",
    "achievement_order": "Изменить порядок достижений",
    "skill_hide": "Скрыть навык",
    "skill_show": "Показать навык",
    "skill_order": "Изменить порядок навыков",
    "group_name": "Переименовать группу",
    "group_hide": "Скрыть группу",
    "group_show": "Показать группу",
    "group_skills": "Поправить состав группы",
    "group_order": "Изменить порядок групп",
    "group_new": "Создать группу",
    "group_delete": "Удалить группу",
}


class RawSuggestion(BaseModel):
    """One operation as the model returns it: only the fields of its kind are read."""

    kind: SuggestionKind
    company_id: str | None = None
    achievement_id: str | None = None
    category_id: str | None = None
    position_id: str | None = None
    wording_id: str | None = None  # a wording's id or `main`
    text: str | None = None
    name: str | None = None  # a new group's
    order: list[str] = Field(default_factory=list)
    skills_add: list[str] = Field(default_factory=list)
    skills_remove: list[str] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)  # a new group's
    after: str | None = None  # a new group's place
    reason: str = ""


class TailorReply(BaseModel):
    """The tool call's payload; the function's name in the prompt is `TailorReply`."""

    suggestions: list[RawSuggestion] = Field(default_factory=list)


class Suggestion(BaseModel):
    id: str
    kind: SuggestionKind
    section: str
    ref: str  # the element, by name (a company, an achievement's start, a skill, a group)
    target: str  # what is done with it
    reason: str
    # Something to warn about before accepting (a removed skill hides achievements, 009 §3.2).
    note: str | None = None
    # In the form of the kind: a string for a text, a list for an order, `{added, removed,
    # skills}` for a stack or a group's composition, `{state}` for showing/hiding,
    # `{name, skills, after}` for a new group.
    before: Any = None
    after: Any = None
    # What is written into the variant's overrides; stored with the adaptation, not sent by API.
    value: dict[str, Any] = Field(default_factory=dict)
    status: Literal["pending", "applied", "rejected"] = "pending"

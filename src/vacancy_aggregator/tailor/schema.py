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
    """One operation as the model returns it: only the fields of its kind are read.

    The descriptions reach the model in the tool schema: they say which kinds need a field, so
    the flat schema is enough without a per-kind union (the built-in prompt has the same list).
    """

    kind: SuggestionKind = Field(
        description="Вид правки; какие поля нужны каждому виду — в списке «вид → поля» промпта."
    )
    company_id: str | None = Field(
        default=None,
        description=(
            "id компании из входа. Нужен видам company_hide/company_show, position, stack и всем "
            "achievement_*; указывайте его явно, даже если компания видна из вложенности входа."
        ),
    )
    achievement_id: str | None = Field(
        default=None,
        description=(
            "id достижения этой компании. Нужен видам achievement_text, achievement_wording, "
            "achievement_hide и achievement_show."
        ),
    )
    category_id: str | None = Field(
        default=None,
        description=(
            "id группы «Навыки». Нужен видам skill_order, group_name, group_hide/group_show, "
            "group_skills и group_delete."
        ),
    )
    position_id: str | None = Field(
        default=None,
        description=(
            "id одной из должностей компании (её поле positions); только для position. "
            "Вместо id можно дать свой текст в text."
        ),
    )
    wording_id: str | None = Field(
        default=None,
        description=(
            "id существующей формулировки достижения (его wordings) или main; только для "
            "achievement_wording."
        ),
    )
    text: str | None = Field(
        default=None,
        description=(
            "Новый текст: title, about, position (если нет position_id), achievement_text, "
            "group_name."
        ),
    )
    name: str | None = Field(
        default=None,
        description=(
            "Имя навыка для skill_hide/skill_show или название новой группы для group_new."
        ),
    )
    order: list[str] = Field(
        default_factory=list,
        description=(
            "Новый порядок: id достижений для achievement_order, имена навыков для skill_order, "
            "id групп для group_order."
        ),
    )
    skills_add: list[str] = Field(
        default_factory=list,
        description=(
            "Какие навыки добавить: технологии компании для stack, навыки группы для group_skills."
        ),
    )
    skills_remove: list[str] = Field(
        default_factory=list,
        description=(
            "Какие навыки убрать: технологии компании для stack, навыки группы для group_skills."
        ),
    )
    skills: list[str] = Field(
        default_factory=list,
        description="Навыки новой группы (group_new), от 1 до 8 имён из резюме.",
    )
    after: str | None = Field(
        default=None,
        description=(
            "id существующей группы, после которой вставить новую (group_new); пусто — в конец."
        ),
    )
    reason: str = Field(default="", description="Короткая причина по-русски, одно предложение.")


class TailorReply(BaseModel):
    """The tool call's payload; the function's name in the prompt is `TailorReply`."""

    suggestions: list[RawSuggestion] = Field(
        default_factory=list,
        description="Предложения в порядке важности, не больше 12.",
    )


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

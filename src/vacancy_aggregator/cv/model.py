"""The profile and the variants' overrides (spec 009 §3, §4; plan §2).

The profile is one document with every element under a stable id. A variant stores only what
differs from its base as a partial document; "sets" are `{key: bool}` maps, so a child can both
add and take back. The chain is resolved by a deep merge of the overrides, root first.
"""

import re
from typing import Any, ClassVar, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_serializer,
    model_validator,
)

from vacancy_aggregator.cv.legacy import upgrade_overrides, upgrade_profile

type Level = Literal["junior", "middle", "senior", "lead"]
type Lang = Literal["ru", "en"]
type Severity = Literal["error", "warning"]

LEVELS: tuple[Level, ...] = ("junior", "middle", "senior", "lead")
LANGS: tuple[Lang, ...] = ("ru", "en")
SECTIONS = ("experience", "education", "skills", "languages")
CONTACT_KINDS = ("telegram", "email", "phone", "linkedin", "github", "site", "other")
DATE_FORMATS = ("YYYY.MM", "MM.YYYY", "month")

_MONTH = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _drop_empty(out: dict[str, Any], *fields: str) -> dict[str, Any]:
    """Fields added later are stored only when set, so older documents stay as they were."""
    for field in fields:
        if not out.get(field):
            out.pop(field, None)
    return out


class _Item(_Model):
    """A profile item a variant includes; `off_by_default` is stored only when set, so documents
    from before it (spec 009 §3.1, 2026-11-15) stay as they were."""

    off_by_default: bool = False  # not in a variant until it includes it (spec 009 §3.1)
    _sparse: ClassVar[tuple[str, ...]] = ()  # later fields, also stored only when set

    @model_serializer(mode="wrap")
    def _without_default(self, handler: Any) -> dict[str, Any]:
        return _drop_empty(handler(self), "off_by_default", *self._sparse)


class Text(_Model):
    """A bilingual text; a missing translation is an error where it is shown (spec §3)."""

    ru: str | None = None
    en: str | None = None

    def get(self, lang: Lang) -> str | None:
        value = self.ru if lang == "ru" else self.en
        return value if value and value.strip() else None

    @property
    def empty(self) -> bool:
        return self.get("ru") is None and self.get("en") is None


def _text(ru: str, en: str) -> Text:
    return Text(ru=ru, en=en)


# Section and field captions of the template; fixed keys, values editable in the profile.
DEFAULT_LABELS: dict[str, Text] = {
    "experience": _text("ОПЫТ", "EXPERIENCE"),
    "education": _text("ОБРАЗОВАНИЕ", "EDUCATION"),
    "skills": _text("НАВЫКИ", "SKILLS"),
    "languages": _text("ЯЗЫКИ", "LANGUAGES"),
    "project": _text("Проект", "Project"),
    "projects": _text("Проекты", "Projects"),
    "achievements": _text("Достижения", "Achievements"),
    "stack": _text("Стек", "Stack"),
    "present": _text("н.в.", "present"),
}


class LevelInfo(_Model):
    position: Text  # the default job title at a company
    title: Text  # the default resume title
    grade: Text | None = None  # `{grade}`; None — the level's default (spec 010 §7.1)


GRADES: dict[Level, str] = {
    "junior": "Junior",
    "middle": "Middle",
    "senior": "Senior",
    "lead": "Lead",
}


def _default_levels() -> dict[Level, LevelInfo]:
    names = {
        "junior": ("Junior-разработчик", "Junior Software Engineer"),
        "middle": ("Разработчик", "Software Engineer"),
        "senior": ("Senior-разработчик", "Senior Software Engineer"),
        "lead": ("Ведущий разработчик", "Lead Software Engineer"),
    }
    return {
        level: LevelInfo(position=_text(*names[level]), title=_text(*names[level]))
        for level in LEVELS
    }


class Contact(_Model):
    id: str
    kind: Literal["telegram", "email", "phone", "linkedin", "github", "site", "other"]
    label: str
    url: str = ""
    off_by_default: bool = False  # not in a variant until it includes it (spec 009 §3.1)


class Location(_Model):
    id: str
    name: Text


class Position(_Model):
    level: Level
    title: Text | None = None  # None — the profile's default for the level
    # Direction id → the title in it (spec 031 §3.3); only additional directions.
    by_direction: dict[str, Text] = {}

    @model_serializer(mode="wrap")
    def _without_empty(self, handler: Any) -> dict[str, Any]:
        return _drop_empty(handler(self), "by_direction")


class Project(_Item):
    id: str
    text: Text


class Achievement(_Item):
    id: str
    text: Text
    levels: list[Level] = []  # empty — for every level
    skills: list[str] = []  # canonical names from the registry; must be in the company's stack
    project: str | None = None  # Project.id of the same company (spec 010 §5)
    directions: list[str] = []  # Direction ids; empty — for every direction (spec 031 §3.3)
    _sparse = ("directions",)


def _month(value: str | None) -> str | None:
    if value is not None and not _MONTH.match(value):
        raise ValueError("ожидается YYYY-MM")
    return value


class Company(_Item):
    id: str
    name: str
    location: str | None = None  # Location.id
    start: str
    end: str | None = None  # None — to the present
    positions: list[Position] = []
    stack: list[str] = []
    projects: list[Project] = []
    achievements: list[Achievement] = []

    @field_validator("start", "end")
    @classmethod
    def _months(cls, value: str | None) -> str | None:
        return _month(value)


class Education(_Item):
    id: str
    name: Text
    qualification: Text = Text()
    location: str | None = None
    start: int | None = None
    end: int


class Language(_Item):
    id: str
    name: Text
    level: Text


class SkillOptions(_Model):
    """How a skill is shown (spec 018 §3); None — inherited (from the parent or the profile)."""

    hide_in_skills: bool | None = None
    hide_in_stacks: bool | None = None
    # Nowhere in the text, not in the match; its own achievements are off (§3.1, §3.2).
    exclude: bool | None = None
    alias: str | None = None  # "" — none (over an inherited one)

    @model_serializer(mode="wrap")
    def _set_only(self, handler: Any) -> dict[str, Any]:
        return {k: v for k, v in handler(self).items() if v is not None}


class SkillCategory(_Item):
    """A group of «Навыки» (spec 018 §3.5); `skills` in the resume's order."""

    id: str
    name: Text
    skills: list[str] = []


class DirectionLevel(_Model):
    title: Text | None = None  # the resume title for the level, over the profile's


class Direction(_Model):
    """A resume direction (spec 031): a registry specialization, its spelling for
    `{direction}` and, unless it is the base one, what differs from the profile."""

    id: str
    specialization: str  # a canonical name of the specializations registry (spec 013)
    title: Text = Text()  # the spelling; empty — the specialization's name
    levels: dict[Level, DirectionLevel] = {}
    about: Text | None = None
    about_by_level: dict[Level, Text] = {}
    skill_options: dict[str, SkillOptions] = {}  # over the profile's, field by field
    skill_categories: dict[str, "CategoryOverride"] = {}  # as a variant's (spec 018 §3.8)
    category_order: list[str] | None = None

    _DIFFS: ClassVar[tuple[str, ...]] = (
        "levels",
        "about",
        "about_by_level",
        "skill_options",
        "skill_categories",
        "category_order",
    )

    @property
    def has_diffs(self) -> bool:
        return any(getattr(self, f) for f in self._DIFFS)

    def spelling(self, lang: Lang) -> str:
        return self.title.get(lang) or self.specialization

    @model_serializer(mode="wrap")
    def _without_empty(self, handler: Any) -> dict[str, Any]:
        return _drop_empty(handler(self), *self._DIFFS)


class Profile(_Model):
    name: Text = Text()
    location: str | None = None
    contacts: list[Contact] = []
    locations: list[Location] = []
    levels: dict[Level, LevelInfo] = Field(default_factory=_default_levels)
    about: Text = Text()
    about_by_level: dict[Level, Text] = {}
    labels: dict[str, Text] = Field(default_factory=lambda: dict(DEFAULT_LABELS))
    companies: list[Company] = []
    education: list[Education] = []
    languages: list[Language] = []
    skill_categories: list[SkillCategory] = []  # spec 018 §3.5
    skill_options: dict[str, SkillOptions] = {}  # spec 018 §3
    # Out of the stacks; in the match without years, hidden in «Навыки» by default (018 §3.6).
    core_skills: list[str] = []
    directions: list[Direction] = []  # the first is the base one (spec 031 §3.1)

    @model_validator(mode="before")
    @classmethod
    def _legacy(cls, data: Any) -> Any:
        return upgrade_profile(data, None) if isinstance(data, dict) else data

    @model_serializer(mode="wrap")
    def _without_empty(self, handler: Any) -> dict[str, Any]:
        return _drop_empty(handler(self), "directions")

    @property
    def base_direction(self) -> Direction | None:
        return self.directions[0] if self.directions else None

    def direction(self, direction_id: str | None) -> Direction | None:
        return next((d for d in self.directions if d.id == direction_id), None)

    @field_validator("levels")
    @classmethod
    def _all_levels(cls, value: dict[Level, LevelInfo]) -> dict[Level, LevelInfo]:
        return {**_default_levels(), **value}

    @field_validator("labels")
    @classmethod
    def _known_labels(cls, value: dict[str, Text]) -> dict[str, Text]:
        unknown = set(value) - set(DEFAULT_LABELS)
        if unknown:
            raise ValueError(f"неизвестные подписи: {', '.join(sorted(unknown))}")
        return {**DEFAULT_LABELS, **value}

    @model_validator(mode="after")
    def _unique_ids(self) -> "Profile":
        seen: set[str] = set()
        groups: list[list[Any]] = [self.contacts, self.locations, self.companies]
        groups += [self.education, self.languages]
        for company in self.companies:
            groups += [company.projects, company.achievements]
        for group in groups:
            for item in group:
                if item.id in seen:
                    raise ValueError(f"повторяется id {item.id!r}")
                seen.add(item.id)
        categories = [c.id for c in self.skill_categories]
        if len(set(categories)) != len(categories):
            raise ValueError("повторяется id категории")
        directions = [d.id for d in self.directions]
        if len(set(directions)) != len(directions):
            raise ValueError("повторяется id направления")
        names = [d.specialization.strip().casefold() for d in self.directions]
        if len(set(names)) != len(names):
            raise ValueError("повторяется специализация направления")
        if any(not d.specialization.strip() for d in self.directions):
            raise ValueError("у направления нет специализации")
        base = self.base_direction
        if base is not None and base.has_diffs:
            raise ValueError("у основного направления не бывает отличий от профиля")
        others = set(directions[1:])
        for company in self.companies:
            for position in company.positions:
                if set(position.by_direction) - others:
                    raise ValueError(
                        f"должность «{company.name}»: текст для неизвестного или основного "
                        "направления"
                    )
        return self


# --- overrides -----------------------------------------------------------------------------------


class Include(_Model):
    include: bool | None = None


class AchievementOverride(_Model):
    include: bool | None = None
    text: Text | None = None


class CompanyOverride(_Model):
    include: bool | None = None
    position: Level | None = None
    page_break: bool | None = None
    position_title: Text | None = None  # the position's text, over the found one (spec 031 §4.2)
    projects: dict[str, Include] | None = None
    achievements: dict[str, AchievementOverride] | None = None
    achievement_order: list[str] | None = None
    stack: dict[str, bool] | None = None  # True — added to the stack, False — removed
    stack_order: list[str] | None = None  # skills first (spec 018 §3.4)


class LanguageOverride(_Model):
    include: bool | None = None
    level: Text | None = None


class CategoryOverride(_Model):
    """A «Навыки» group in a variant (spec 018 §3.8): only what differs; an id not in the
    profile is the variant's own group."""

    include: bool | None = None
    name: Text | None = None  # over the profile's, each language on its own
    skills: dict[str, bool] | None = None  # True — added (at the end), False — removed

    @model_serializer(mode="wrap")
    def _set_only(self, handler: Any) -> dict[str, Any]:
        return {k: v for k, v in handler(self).items() if v is not None}


class Layout(_Model):
    justify: bool | None = None
    date_format: Literal["YYYY.MM", "MM.YYYY", "month"] | None = None
    filename: str | None = None
    max_pages: int | None = Field(default=None, ge=1)
    template: str | None = None  # the PDF's: `builtin:latex`, `builtin:html` or an own one's id
    markdown_template: str | None = None  # spec 010 §4.1
    text_template: str | None = None
    group_by_project: bool | None = None  # spec 010 §5
    section_breaks: dict[Literal["experience", "education", "skills", "languages"], bool] | None = (
        None
    )


class Overrides(_Model):
    lang: Lang | None = None
    level: Level | None = None
    direction: str | None = None  # a Direction id (spec 031 §4.1)
    title: Text | None = None
    about: Text | None = None
    show_projects: bool | None = None
    company_order: list[str] | None = None
    companies: dict[str, CompanyOverride] | None = None
    skills: dict[str, SkillOptions] | None = None  # over the profile's (spec 018 §3)
    core_skills: dict[str, bool] | None = None  # over the profile's (spec 010 §6)
    skill_order: dict[str, list[str]] | None = None  # {category id: skills first}
    skill_categories: dict[str, CategoryOverride] | None = None  # spec 018 §3.8
    category_order: list[str] | None = None  # group ids first
    education: dict[str, Include] | None = None
    languages: dict[str, LanguageOverride] | None = None
    contacts: dict[str, Include] | None = None
    layout: Layout | None = None

    @model_validator(mode="before")
    @classmethod
    def _legacy(cls, data: Any) -> Any:
        return upgrade_overrides(data) if isinstance(data, dict) else data


def clean(overrides: dict[str, Any]) -> dict[str, Any]:
    """Validated overrides as stored: no nulls, no empty maps (they mean "inherit")."""
    return _prune(Overrides.model_validate(overrides).model_dump(exclude_none=True))


def _prune(value: Any) -> Any:
    if isinstance(value, dict):
        out = {k: _prune(v) for k, v in value.items()}
        return {k: v for k, v in out.items() if v != {}}
    return value


def merge(*docs: dict[str, Any]) -> dict[str, Any]:
    """Deep merge, later documents win; lists and scalars are replaced as a whole."""
    out: dict[str, Any] = {}
    for doc in docs:
        for k, v in doc.items():
            if isinstance(v, dict) and isinstance(out.get(k), dict):
                out[k] = merge(out[k], v)
            else:
                out[k] = v
    return out


Direction.model_rebuild()
Profile.model_rebuild()

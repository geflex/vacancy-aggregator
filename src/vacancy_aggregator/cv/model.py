"""The profile and the variants' overrides (spec 009 §3, §4; plan §2).

The profile is one document with every element under a stable id. A variant stores only what
differs from its base as a partial document; "sets" are `{key: bool}` maps, so a child can both
add and take back. The chain is resolved by a deep merge of the overrides, root first.
"""

import re
from typing import Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_serializer,
    model_validator,
)

from vacancy_aggregator.cv.legacy import upgrade_overrides, upgrade_profile
from vacancy_aggregator.cv.levels import (
    overrides_without_level,
    profile_for_level,
    profile_has_levels,
)
from vacancy_aggregator.cv.projects import drop_show_projects

type Lang = Literal["ru", "en"]
type Severity = Literal["error", "warning"]

LANGS: tuple[Lang, ...] = ("ru", "en")
SECTIONS = ("experience", "education", "skills", "languages")
CONTACT_KINDS = ("telegram", "email", "phone", "linkedin", "github", "site", "other")
DATE_FORMATS = ("YYYY.MM", "MM.YYYY", "month")

_MONTH = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Item(_Model):
    """A profile item a variant includes; `off_by_default` is stored only when set, so documents
    from before it (spec 009 §3.1, 2026-11-15) stay as they were."""

    off_by_default: bool = False  # not in a variant until it includes it (spec 009 §3.1)

    @model_serializer(mode="wrap")
    def _without_default(self, handler: Any) -> dict[str, Any]:
        out: dict[str, Any] = handler(self)
        if not out.get("off_by_default"):
            out.pop("off_by_default", None)
        return out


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
    """A job title a company can show; the company's first one is its default (spec 031 §3.2)."""

    id: str
    title: Text


MAIN_WORDING = "main"  # the achievement's own text in a variant's choice (spec 031 §4.3)


class Wording(_Model):
    """An additional wording of an achievement (spec 031 §3.3)."""

    id: str
    label: str = ""  # for the choice in a variant; none — the start of the text
    text: Text
    skills: list[str] = []  # its own (spec 031 §3.3); must be in the company's stack


class Project(_Item):
    id: str
    text: Text


class Achievement(_Item):
    id: str
    text: Text  # the main wording
    label: str = ""  # the main wording's, for the choice in a variant (spec 031 §3.3)
    wordings: list[Wording] = []
    # The main wording's: canonical names from the registry; must be in the company's stack.
    skills: list[str] = []
    project: str | None = None  # Project.id of the same company (spec 010 §5)

    def all_skills(self) -> list[str]:
        """Of every wording, without repeats: where an achievement mentions a skill (031 §3.3)."""
        out: dict[str, str] = {}
        for skill in [*self.skills, *(s for w in self.wordings for s in w.skills)]:
            out.setdefault(skill.casefold(), skill)
        return list(out.values())


def _month(value: str | None) -> str | None:
    if value is not None and not _MONTH.match(value):
        raise ValueError("ожидается YYYY-MM")
    return value


class Company(_Item):
    id: str
    name: str
    # The name in an English resume; none — the Russian one is shown (spec 033 §3).
    name_en: str | None = None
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

    @model_validator(mode="after")
    def _unique_inner_ids(self) -> "Company":
        positions = [p.id for p in self.positions]
        if len(set(positions)) != len(positions):
            raise ValueError(f"повторяется id должности ({self.name})")
        for achievement in self.achievements:
            wordings = [w.id for w in achievement.wordings]
            if MAIN_WORDING in wordings or len(set(wordings)) != len(wordings):
                raise ValueError(f"повторяется id формулировки ({self.name})")
        return self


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


class Profile(_Model):
    name: Text = Text()
    location: str | None = None
    contacts: list[Contact] = []
    locations: list[Location] = []
    # A new profile's: no personal data in git (spec 009 §9); was the level catalog's (031 §3.1).
    title: Text = Field(default_factory=lambda: _text("Разработчик", "Software Engineer"))
    about: Text = Text()
    labels: dict[str, Text] = Field(default_factory=lambda: dict(DEFAULT_LABELS))
    companies: list[Company] = []
    education: list[Education] = []
    languages: list[Language] = []
    skill_categories: list[SkillCategory] = []  # spec 018 §3.5
    skill_options: dict[str, SkillOptions] = {}  # spec 018 §3
    # Out of the stacks; in the match without years, hidden in «Навыки» by default (018 §3.6).
    core_skills: list[str] = []

    @model_validator(mode="before")
    @classmethod
    def _legacy(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        data = upgrade_profile(data, None)
        # Not brought by the start step (spec 031 §5.3): seen as a senior resume saw it.
        return profile_for_level(data, "senior") if profile_has_levels(data) else data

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
        return self


# --- overrides -----------------------------------------------------------------------------------


class Include(_Model):
    include: bool | None = None


class AchievementOverride(_Model):
    include: bool | None = None
    # One choice (spec 031 §4.3): an own text or a wording (`main` — the main one), not both.
    text: Text | None = None
    wording: str | None = None

    @model_validator(mode="after")
    def _one_choice(self) -> "AchievementOverride":
        if self.text is not None and self.wording is not None:
            raise ValueError("у достижения и свой текст, и формулировка")
        return self


class CompanyOverride(_Model):
    include: bool | None = None
    # One choice (spec 031 §4.2): a position's id or an own text, not both.
    position: str | None = None
    position_text: Text | None = None
    page_break: bool | None = None
    show_projects: bool | None = None  # spec 010 §5
    projects: dict[str, Include] | None = None
    achievements: dict[str, AchievementOverride] | None = None
    achievement_order: list[str] | None = None
    stack: dict[str, bool] | None = None  # True — added to the stack, False — removed
    stack_order: list[str] | None = None  # skills first (spec 018 §3.4)

    @model_validator(mode="after")
    def _one_choice(self) -> "CompanyOverride":
        if self.position is not None and self.position_text is not None:
            raise ValueError("у компании и должность, и свой текст должности")
        return self


class LanguageOverride(_Model):
    include: bool | None = None
    level: Text | None = None


class CategoryOverride(_Model):
    """A «Навыки» group in a variant (spec 018 §3.8): only what differs; an id not in the
    profile is the variant's own group."""

    include: bool | None = None
    name: Text | None = None  # over the profile's, each language on its own
    skills: dict[str, bool] | None = None  # True — added (at the end), False — removed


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
    title: Text | None = None
    about: Text | None = None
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
        if not isinstance(data, dict):
            return data
        return drop_show_projects(overrides_without_level(upgrade_overrides(data)))


def clean(overrides: dict[str, Any]) -> dict[str, Any]:
    """Validated overrides as stored: no nulls, no empty maps (they mean "inherit")."""
    return _prune(Overrides.model_validate(overrides).model_dump(exclude_none=True))


def _prune(value: Any) -> Any:
    if isinstance(value, dict):
        out = {k: _prune(v) for k, v in value.items()}
        return {k: v for k, v in out.items() if v != {}}
    return value


# One choice stored under two keys (spec 031 §4.2–§4.3): a later document setting one takes the
# other back, so the nearest choice wins.
_EXCLUSIVE = {
    "text": "wording",
    "wording": "text",
    "position": "position_text",
    "position_text": "position",
}


def merge(*docs: dict[str, Any]) -> dict[str, Any]:
    """Deep merge, later documents win; lists and scalars are replaced as a whole. Of the keys
    of one choice (`_EXCLUSIVE`) the later document's wins."""
    out: dict[str, Any] = {}
    for doc in docs:
        for k, v in doc.items():
            if isinstance(v, dict) and isinstance(out.get(k), dict):
                out[k] = merge(out[k], v)
            else:
                out[k] = v
            other = _EXCLUSIVE.get(k)
            if other is not None and other not in doc:
                out.pop(other, None)
    return out

"""What resolving a variant gives: the resume as shown, issues, element states."""

from pydantic import BaseModel

from vacancy_aggregator.cv.model import (
    Lang,
    Severity,
)


class Issue(BaseModel):
    severity: Severity
    ref: str
    message: str


class ElementState(BaseModel):
    """Whether an element is in the resume, and whether it would be without manual choice."""

    included: bool
    auto: bool


class RItem(BaseModel):
    id: str
    text: str
    project: str | None = None  # an achievement's project id (spec 010 §5)


class RProjectGroup(BaseModel):
    """A shown project with its shown achievements, for templates that group (spec 010 §5)."""

    project: RItem
    achievements: list[RItem]


class RCompany(BaseModel):
    id: str
    name: str
    location: str
    position: str
    dates: str
    projects: list[RItem]
    achievements: list[RItem]
    groups: list[RProjectGroup]
    ungrouped: list[RItem]  # achievements without a shown project
    stack: list[str]  # shown, by their shown names (spec 018 §3.3)
    stack_names: list[str] = []  # canonical, parallel to `stack`, for comparing (spec 032 §3.4)
    page_break: bool
    skills: list[str] = []  # canonical, not excluded from the match: the experience (018 §3.2)


class RSkillGroup(BaseModel):
    category: str  # the profile category's id (spec 018 §3.5)
    name: str  # in the resume's language
    skills: list[str]  # shown names
    names: list[str] = []  # canonical, as `skills`


class REducation(BaseModel):
    id: str
    name: str
    qualification: str
    location: str
    dates: str


class RLanguage(BaseModel):
    id: str
    name: str
    level: str


class RContact(BaseModel):
    id: str
    kind: str
    label: str
    url: str


class RLayout(BaseModel):
    justify: bool
    date_format: str
    filename: str
    max_pages: int | None
    section_breaks: dict[str, bool]
    template: str  # the chosen template id; the storage falls back if it is gone
    markdown_template: str
    text_template: str
    group_by_project: bool  # spec 010 §5; false when no project is shown


class ResolvedCv(BaseModel):
    lang: Lang
    name: str
    title: str
    location: str
    contacts: list[RContact]
    about: str
    companies: list[RCompany]
    education: list[REducation]
    languages: list[RLanguage]
    skills: list[RSkillGroup]
    # Not shown by themselves, unless out of the stacks with «скрыть в навыках» off; in the
    # match without years when out of the stacks (spec 018 §3.6).
    core_skills: list[str]
    excluded_from_match: list[str] = []  # canonical; not claimed whatever is shown (spec 018 §3.2)
    labels: dict[str, str]
    layout: RLayout


class Resolution(BaseModel):
    cv: ResolvedCv
    issues: list[Issue]
    elements: dict[str, ElementState]
    # The chosen position of a shown company (`companies.<c>.position` → its id or `own`) and the
    # wording of a shown achievement (`companies.<c>.achievements.<a>` → `main`, an id or `own`).
    choices: dict[str, str] = {}

    @property
    def errors(self) -> list[Issue]:
        return [i for i in self.issues if i.severity == "error"]

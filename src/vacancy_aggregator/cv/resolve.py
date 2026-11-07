"""A variant resolved against the profile: what the resume shows, and what is wrong with it
(spec 009 §4, §5; plan §3). Pure: profile, merged overrides, registry and today in.

`ref` of an issue or an element state is the element's path, `companies.<id>.achievements.<id>`:
the editor jumps to it.
"""

import re
from collections.abc import Iterable
from datetime import date
from typing import Any

from pydantic import BaseModel

from vacancy_aggregator.cv.model import (
    GRADES,
    LEVELS,
    Achievement,
    Company,
    CompanyOverride,
    Lang,
    Level,
    Overrides,
    Profile,
    Severity,
    SkillOptions,
    Text,
)
from vacancy_aggregator.skills.registry import Registry, key

DEFAULT_LANG: Lang = "ru"
DEFAULT_LEVEL: Level = "senior"
DEFAULT_FILENAME = "{name}_{grade}_Python"
DEFAULT_TEMPLATE = "builtin:latex"
DEFAULT_MARKDOWN_TEMPLATE = "builtin:markdown"  # spec 010 §4.1
DEFAULT_TEXT_TEMPLATE = "builtin:text"

_MONTHS = {
    "ru": "январь февраль март апрель май июнь июль август сентябрь октябрь ноябрь декабрь",
    "en": "January February March April May June July August September October November December",
}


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
    level: Level
    grade: str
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

    @property
    def errors(self) -> list[Issue]:
        return [i for i in self.issues if i.severity == "error"]


# --- dates ---------------------------------------------------------------------------------------


def _month_index(value: str) -> int:
    year, month = value.split("-")
    return int(year) * 12 + int(month) - 1


def _interval(company: Company, today: date) -> tuple[int, int]:
    """Months `[start, end)`; the end month counts: 2025-07..2026-07 is 13 months."""
    end = _month_index(company.end) if company.end else today.year * 12 + today.month - 1
    return _month_index(company.start), end + 1


def union_months(intervals: Iterable[tuple[int, int]]) -> int:
    """Months covered by the intervals; overlaps are counted once."""
    total, current = 0, None
    for start, end in sorted(intervals):
        if current is None or start > current[1]:
            if current is not None:
                total += current[1] - current[0]
            current = [start, end]
        else:
            current[1] = max(current[1], end)
    if current is not None:
        total += current[1] - current[0]
    return total


def experience_months(companies: Iterable[Company], today: date) -> int:
    return union_months(_interval(c, today) for c in companies)


def years_of_experience(companies: Iterable[Company], today: date) -> int:
    """`{years}`: the experience at the resume's companies in full years (spec 009 §3.1)."""
    return experience_months(companies, today) // 12


def _format_month(value: str, fmt: str, lang: Lang) -> str:
    year, month = value.split("-")
    if fmt == "MM.YYYY":
        return f"{month}.{year}"
    if fmt == "month":
        return f"{_MONTHS[lang].split()[int(month) - 1]} {year}"
    return f"{year}.{month}"


# --- filename ------------------------------------------------------------------------------------

_LATIN = "a b v g d e e zh z i y k l m n o p r s t u f kh ts ch sh shch - y - e yu ya"
_TRANSLIT = dict(zip("абвгдеёжзийклмнопрстуфхцчшщъыьэюя", _LATIN.split(" "), strict=True))


def _translit(text: str) -> str:
    out = []
    for ch in text:
        low = ch.lower()
        if low in _TRANSLIT:
            t = _TRANSLIT[low].replace("-", "")
            out.append(t.capitalize() if ch != low else t)
        else:
            out.append(ch)
    return "".join(out)


def filename(template: str, *, name: str, title: str, grade: str, lang: Lang) -> str:
    """`{name}_{grade}_Python` → `Dmitry_Geflikh_Senior_Python.pdf` (spec 010 §7.1)."""
    values = {"{name}": name, "{title}": title, "{grade}": grade, "{lang}": lang}
    text = re.sub(r"\{(name|title|grade|lang)\}", lambda m: values[m.group()], template)
    text = _translit(text)
    text = re.sub(r"[^\w.-]+", "_", text, flags=re.ASCII).strip("_.")
    return f"{text or 'cv'}.pdf"


# --- resolving -----------------------------------------------------------------------------------

_PLACEHOLDER = re.compile(r"\{\{|\}\}|\{years\}|\{grade\}")


class _Resolver:
    def __init__(self, profile: Profile, raw: dict[str, Any], registry: Registry, today: date):
        self.p = profile
        self.o = Overrides.model_validate(raw)
        self.registry = registry
        self.lang: Lang = self.o.lang or DEFAULT_LANG
        self.level: Level = self.o.level or DEFAULT_LEVEL
        included = [c for c in profile.companies if self.company_override(c).include is not False]
        self.years = str(years_of_experience(included, today))
        own_grade = profile.levels[self.level].grade
        self.grade = (own_grade and own_grade.get(self.lang)) or GRADES[self.level]
        self.today = today
        self.issues: list[Issue] = []
        self.elements: dict[str, ElementState] = {}
        self.locations = {loc.id: loc.name for loc in profile.locations}

    def issue(self, severity: Severity, ref: str, message: str) -> None:
        self.issues.append(Issue(severity=severity, ref=ref, message=message))

    def t(self, text: Text | None, ref: str, what: str, *, required: bool = True) -> str:
        """The text in the resume's language, `{years}` and `{grade}` filled in."""
        value = text.get(self.lang) if text else None
        if value is None:
            if required or (text is not None and not text.empty):
                self.issue("error", ref, f"{what}: нет перевода ({self.lang})")
            return ""
        return _PLACEHOLDER.sub(
            lambda m: {"{{": "{", "}}": "}", "{grade}": self.grade}.get(m.group(), self.years),
            value,
        ).strip()

    def location(self, location_id: str | None, ref: str) -> str:
        if location_id is None:
            return ""
        if location_id not in self.locations:
            self.issue("warning", ref, f"неизвестная локация {location_id!r}")
            return ""
        return self.t(self.locations[location_id], ref, "локация")

    # --- skills ---

    def skill_options(self) -> dict[str, SkillOptions]:
        """Effective options by `key`: the profile's, then the variant's, field by field."""
        out: dict[str, dict[str, Any]] = {}
        for values in (self.p.skill_options, self.o.skills or {}):
            for skill, options in values.items():
                own = out.setdefault(key(skill), {})
                own.update(options.model_dump(exclude_none=True))
        return {k: SkillOptions(**v) for k, v in out.items()}

    def option(self, skill: str, field: str) -> bool:
        """`exclude` implies both hiding flags (spec 018 §3.1)."""
        options = self.options.get(key(skill))
        if options is None:
            return False
        return bool(getattr(options, field) or (field.startswith("hide_") and options.exclude))

    def label(self, skill: str) -> str:
        options = self.options.get(key(skill))
        return (options and options.alias and options.alias.strip()) or skill

    @staticmethod
    def flags(values: dict[str, bool] | None, base: Iterable[str] = ()) -> set[str]:
        """A {skill: bool} override over a base set, by `key`."""
        out = {key(s): s for s in base}
        for skill, on in (values or {}).items():
            if on:
                out[key(skill)] = skill
            else:
                out.pop(key(skill), None)
        return set(out)

    def stack(self, company: Company) -> list[str]:
        """The company's stack in the variant, before excluded skills."""
        changes = self.company_override(company).stack or {}
        removed = {key(s) for s, on in changes.items() if not on}
        stack = [s for s, on in changes.items() if on]
        stack = [s for s in [*company.stack, *stack] if key(s) not in removed]
        out: dict[str, str] = {}
        for skill in stack:
            out.setdefault(key(skill), skill)  # no repeats
        first = {key(s): i for i, s in enumerate(self.company_override(company).stack_order or [])}
        return sorted(out.values(), key=lambda s: first.get(key(s), len(first)))

    def company_override(self, company: Company) -> CompanyOverride:
        return (self.o.companies or {}).get(company.id) or CompanyOverride()

    # --- sections ---

    def companies(self) -> list[tuple[Company, list[str]]]:
        by_id = {c.id: c for c in self.p.companies}
        order = [by_id[i] for i in dict.fromkeys(self.o.company_order or []) if i in by_id]
        rest = [c for c in self.p.companies if c not in order]
        order += sorted(rest, key=lambda c: c.start, reverse=True)
        out = []
        for company in order:
            ref = f"companies.{company.id}"
            include = self.company_override(company).include
            self.elements[ref] = ElementState(included=include is not False, auto=True)
            if include is False:
                continue
            out.append((company, self.stack(company)))
        return out

    def position(self, company: Company, ref: str) -> str:
        manual = self.company_override(company).position
        if manual is not None:
            level = manual
        else:
            top = LEVELS.index(self.level)
            fitting = [p.level for p in company.positions if LEVELS.index(p.level) <= top]
            if not fitting:
                self.issue("error", ref, f"нет должности не выше уровня {self.level}")
                return ""
            level = max(fitting, key=LEVELS.index)
        own = next((p.title for p in company.positions if p.level == level and p.title), None)
        return self.t(own or self.p.levels[level].position, ref, "должность")

    def achievement_auto(
        self, achievement: Achievement, hidden_by: set[str], excluded_projects: set[str]
    ) -> bool:
        if achievement.levels and self.level not in achievement.levels:
            return False
        if achievement.project in excluded_projects:
            return False
        return not (achievement.skills and all(key(s) in hidden_by for s in achievement.skills))

    def company(self, company: Company, stack: list[str]) -> RCompany:
        ref = f"companies.{company.id}"
        override = self.company_override(company)
        date_format = (self.o.layout and self.o.layout.date_format) or "YYYY.MM"
        start = _format_month(company.start, date_format, self.lang)
        end = (
            _format_month(company.end, date_format, self.lang)
            if company.end
            else self.t(self.p.labels["present"], "labels.present", "подпись «н.в.»")
        )
        projects = []
        excluded_projects: set[str] = set()  # by hand; hide their achievements (spec 010 §5)
        show_projects = self.o.show_projects is not False
        for project in company.projects:
            pref = f"{ref}.projects.{project.id}"
            own_project = (override.projects or {}).get(project.id)
            manual = own_project.include if own_project else None
            if manual is False:
                excluded_projects.add(project.id)
            included = show_projects and manual is not False
            self.elements[pref] = ElementState(included=included, auto=show_projects)
            if included:
                projects.append(RItem(id=project.id, text=self.t(project.text, pref, "проект")))

        stack_keys = {key(s) for s in stack}
        removed = {key(s) for s in company.stack} - stack_keys
        hidden_by = removed | {key(s) for s in stack if self.option(s, "exclude")}
        by_id = {a.id: a for a in company.achievements}
        order = [by_id[i] for i in dict.fromkeys(override.achievement_order or []) if i in by_id]
        order += [a for a in company.achievements if a not in order]
        achievements = []
        for achievement in order:
            aref = f"{ref}.achievements.{achievement.id}"
            own = (override.achievements or {}).get(achievement.id)
            auto = self.achievement_auto(achievement, hidden_by, excluded_projects)
            included = own.include if own and own.include is not None else auto
            self.elements[aref] = ElementState(included=included, auto=auto)
            if not included:
                continue
            text = own.text if own and own.text and not own.text.empty else achievement.text
            achievements.append(
                RItem(
                    id=achievement.id,
                    text=self.t(text, aref, "достижение"),
                    project=achievement.project,
                )
            )
            for skill in achievement.skills:
                if key(skill) not in stack_keys:
                    self.issue("error", aref, f"технология «{skill}» не в стеке компании")
        if not achievements:
            self.issue("warning", ref, f"у компании «{company.name}» нет достижений")
        groups = [
            RProjectGroup(project=p, achievements=[a for a in achievements if a.project == p.id])
            for p in projects
        ]
        shown = {p.id for p in projects}
        return RCompany(
            id=company.id,
            name=company.name,
            location=self.location(company.location, ref),
            position=self.position(company, ref),
            dates=f"{start} – {end}",
            projects=projects,
            achievements=achievements,
            groups=groups,
            ungrouped=[a for a in achievements if a.project not in shown],
            stack=[self.label(s) for s in stack if not self.option(s, "hide_in_stacks")],
            page_break=override.page_break is True,
            skills=[s for s in stack if not self.option(s, "exclude")],
        )

    def skills(self, stacks: list[list[str]], core: list[str]) -> list[RSkillGroup]:
        """«Навыки»: the stacks' skills not hidden in it and the core skills out of the stacks
        shown there by «скрыть в навыках» off — it is on for them by default (018 §3.6)."""
        names: dict[str, str] = {}
        for stack in stacks:
            for skill in stack:
                names.setdefault(key(skill), skill)
        unmentioned = []
        for skill in core:
            options = self.options.get(key(skill))
            if key(skill) in names or self.option(skill, "exclude"):
                continue
            if options is not None and options.hide_in_skills is False:
                names[key(skill)] = skill
                unmentioned.append(skill)
        shown: dict[str, str] = {}
        for k, skill in names.items():
            if skill in unmentioned or not self.option(skill, "hide_in_skills"):
                entry = self.registry.entry(skill)
                if entry is None:
                    self.issue("warning", f"skills.{skill}", f"навыка «{skill}» нет в реестре")
                shown[k] = entry.name if entry else skill
        in_category = {key(s) for c in self.p.skill_categories for s in c.skills}
        for skill in unmentioned:
            if key(skill) not in in_category:
                self.issue("warning", f"skills.{skill}", f"у навыка «{skill}» нет категории")
        groups = []
        seen: dict[str, str] = {}  # shown name → skill, for repeats
        for category in self.p.skill_categories:
            at = {key(s): i for i, s in enumerate(category.skills)}
            own = (self.o.skill_order or {}).get(category.id, [])
            first = {key(s): i for i, s in enumerate(own)}
            members = sorted(
                (shown[k] for k in at if k in shown),
                key=lambda s: (first.get(key(s), len(first)), at[key(s)]),
            )
            if not members:
                continue
            labels = [self.label(s) for s in members]
            for skill, shown_name in zip(members, labels, strict=True):
                other = seen.setdefault(key(shown_name), skill)
                if key(other) != key(skill):
                    self.issue(
                        "warning",
                        f"skills.{skill}",
                        f"«{other}» и «{skill}» показываются одинаково: «{shown_name}»",
                    )
            name = category.name.get(self.lang) or category.name.get("ru") or category.id
            groups.append(
                RSkillGroup(category=category.id, name=name, skills=labels, names=members)
            )
        return groups

    def orphans(self) -> None:
        companies = {c.id: c for c in self.p.companies}
        for cid, override in (self.o.companies or {}).items():
            company = companies.get(cid)
            if company is None:
                self.issue("error", f"orphan:companies.{cid}", "переопределение удалённой компании")
                continue
            for kind, items in (
                ("projects", company.projects),
                ("achievements", company.achievements),
            ):
                ids = {i.id for i in items}
                for item_id in getattr(override, kind) or {}:
                    if item_id not in ids:
                        self.issue(
                            "error",
                            f"orphan:companies.{cid}.{kind}.{item_id}",
                            f"переопределение удалённого элемента ({company.name})",
                        )
        for kind, ids in (
            ("education", {i.id for i in self.p.education}),
            ("languages", {i.id for i in self.p.languages}),
            ("contacts", {i.id for i in self.p.contacts}),
        ):
            for item_id in getattr(self.o, kind) or {}:
                if item_id not in ids:
                    self.issue(
                        "error", f"orphan:{kind}.{item_id}", "переопределение удалённого элемента"
                    )

    def resolve(self) -> Resolution:
        self.orphans()
        self.options = self.skill_options()
        included = self.companies()
        companies = [self.company(c, stack) for c, stack in included]
        if not companies:
            self.issue("warning", "companies", "в резюме нет опыта")
        core = self.flags(self.o.core_skills, self.p.core_skills)
        core_names = {key(s): s for s in [*self.p.core_skills, *(self.o.core_skills or {})]}
        core_skills = [n for k, n in core_names.items() if k in core]
        skills = self.skills([stack for _, stack in included], core_skills)

        education = []
        for item in self.p.education:
            ref = f"education.{item.id}"
            own_item = (self.o.education or {}).get(item.id)
            include = own_item.include if own_item else None
            self.elements[ref] = ElementState(included=include is not False, auto=True)
            if include is False:
                continue
            dates = f"{item.start} – {item.end}" if item.start else str(item.end)
            education.append(
                REducation(
                    id=item.id,
                    name=self.t(item.name, ref, "учреждение"),
                    qualification=self.t(item.qualification, ref, "квалификация", required=False),
                    location=self.location(item.location, ref),
                    dates=dates,
                )
            )
        languages = []
        for language in self.p.languages:
            ref = f"languages.{language.id}"
            own = (self.o.languages or {}).get(language.id)
            self.elements[ref] = ElementState(
                included=not (own and own.include is False), auto=True
            )
            if own and own.include is False:
                continue
            level = own.level if own and own.level and not own.level.empty else language.level
            languages.append(
                RLanguage(
                    id=language.id,
                    name=self.t(language.name, ref, "язык"),
                    level=self.t(level, ref, "уровень языка"),
                )
            )
        contacts = []
        for contact in self.p.contacts:
            ref = f"contacts.{contact.id}"
            own_contact = (self.o.contacts or {}).get(contact.id)
            auto = not contact.off_by_default  # spec 009 §4.2
            shown = own_contact.include if own_contact and own_contact.include is not None else auto
            self.elements[ref] = ElementState(included=shown, auto=auto)
            if shown:
                contacts.append(RContact(**contact.model_dump(exclude={"off_by_default"})))

        about = self.o.about if self.o.about and not self.o.about.empty else None
        about = about or self.p.about_by_level.get(self.level) or self.p.about
        title = self.o.title if self.o.title and not self.o.title.empty else None
        title = title or self.p.levels[self.level].title
        name = self.t(self.p.name, "name", "имя")
        title_text = self.t(title, "title", "заголовок")
        layout = self.o.layout
        breaks = (layout.section_breaks if layout else None) or {}
        labels = {k: self.t(v, f"labels.{k}", f"подпись «{k}»") for k, v in self.p.labels.items()}
        own_grade = self.p.levels[self.level].grade
        file_grade = (own_grade and own_grade.get("en")) or GRADES[self.level]
        cv = ResolvedCv(
            lang=self.lang,
            level=self.level,
            grade=self.grade,
            name=name,
            title=title_text,
            location=self.location(self.p.location, "location"),
            contacts=contacts,
            about=self.t(about, "about", "«О себе»", required=False),
            companies=companies,
            education=education,
            languages=languages,
            skills=skills,
            core_skills=core_skills,
            excluded_from_match=[k for k, o in self.options.items() if o.exclude],
            labels=labels,
            layout=RLayout(
                justify=not (layout and layout.justify is False),
                date_format=(layout and layout.date_format) or "YYYY.MM",
                filename=filename(
                    (layout and layout.filename) or DEFAULT_FILENAME,
                    name=self.p.name.get("en") or name,
                    title=title_text,
                    grade=file_grade,
                    lang=self.lang,
                ),
                max_pages=layout.max_pages if layout else None,
                section_breaks={k: v for k, v in breaks.items() if v},
                template=(layout and layout.template) or DEFAULT_TEMPLATE,
                markdown_template=(layout and layout.markdown_template)
                or DEFAULT_MARKDOWN_TEMPLATE,
                text_template=(layout and layout.text_template) or DEFAULT_TEXT_TEMPLATE,
                group_by_project=bool(layout and layout.group_by_project)
                and self.o.show_projects is not False,
            ),
        )
        return Resolution(cv=cv, issues=self.issues, elements=self.elements)


def resolve(
    profile: Profile, overrides: dict[str, Any], registry: Registry, today: date
) -> Resolution:
    """`overrides` — the merged chain (`model.merge`)."""
    return _Resolver(profile, overrides, registry, today).resolve()

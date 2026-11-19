"""Resolving a variant against the profile (spec 009 §4, §5)."""

import re
from collections.abc import Iterable
from datetime import date
from typing import Any

from vacancy_aggregator.cv.categories import orphan_groups, variant_categories
from vacancy_aggregator.cv.model import (
    MAIN_WORDING,
    Achievement,
    AchievementOverride,
    Company,
    CompanyOverride,
    Lang,
    Overrides,
    Profile,
    Severity,
    SkillOptions,
    Text,
)
from vacancy_aggregator.cv.projects import expand_show_projects
from vacancy_aggregator.cv.resolve.dates import _format_month, filename, years_of_experience
from vacancy_aggregator.cv.resolve.models import (
    ElementState,
    Issue,
    RCompany,
    RContact,
    REducation,
    Resolution,
    ResolvedCv,
    RItem,
    RLanguage,
    RLayout,
    RProjectGroup,
    RSkillGroup,
)
from vacancy_aggregator.skills.registry import Registry, key

DEFAULT_LANG: Lang = "ru"


DEFAULT_FILENAME = "{name}_{title}"  # spec 031 §4.4


DEFAULT_TEMPLATE = "builtin:latex"


DEFAULT_MARKDOWN_TEMPLATE = "builtin:markdown"  # spec 010 §4.1


DEFAULT_TEXT_TEMPLATE = "builtin:text"


_PLACEHOLDER = re.compile(r"\{\{|\}\}|\{years\}")


def _included(include: bool | None, off_by_default: bool) -> bool:
    """A variant's include over the profile's default (spec 009 §3.1)."""
    return include if include is not None else not off_by_default


class _Resolver:
    def __init__(
        self,
        profile: Profile,
        raw: dict[str, Any],
        registry: Registry,
        today: date,
        show_projects: bool | None = None,
        lang: Lang | None = None,
    ):
        self.p = profile
        # The legacy top-level `show_projects` becomes per-company before validation (010 §5).
        companies = [c.id for c in profile.companies]
        self.o = Overrides.model_validate(expand_show_projects(raw, companies))
        self.registry = registry
        # `lang` — a view/build in another language (spec 033 §4, §5); overrides the variant's one.
        self.lang: Lang = lang or self.o.lang or DEFAULT_LANG
        # `True`/`False` — projects shown/hidden in every company regardless of its setting; `None`
        # — each company's own (the text outputs pass `True`, spec 010 §4.1).
        self.show_projects = show_projects
        included = [c for c in profile.companies if self.company_included(c)]
        self.years = str(years_of_experience(included, today))
        self.today = today
        self.issues: list[Issue] = []
        self.elements: dict[str, ElementState] = {}
        self.choices: dict[str, str] = {}  # spec 031 §8.1
        self.locations = {loc.id: loc.name for loc in profile.locations}
        self.categories = variant_categories(profile.skill_categories, self.o)  # 018 §3.8

    def issue(self, severity: Severity, ref: str, message: str) -> None:
        self.issues.append(Issue(severity=severity, ref=ref, message=message))

    def t(self, text: Text | None, ref: str, what: str, *, required: bool = True) -> str:
        """The text in the resume's language, `{years}` filled in."""
        value = text.get(self.lang) if text else None
        if value is None:
            if required or (text is not None and not text.empty):
                self.issue("error", ref, f"{what}: нет перевода ({self.lang})")
            return ""
        return _PLACEHOLDER.sub(
            lambda m: {"{{": "{", "}}": "}"}.get(m.group(), self.years),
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

    def company_included(self, company: Company) -> bool:
        return _included(self.company_override(company).include, company.off_by_default)

    def any_projects(self) -> bool:
        """Whether any included company that has projects shows them (spec 010 §5)."""
        return any(
            c.projects and self.company_shows_projects(c)
            for c in self.p.companies
            if self.company_included(c)
        )

    def company_shows_projects(self, company: Company) -> bool:
        """The company's own `show_projects`, unless the resolver forces it (spec 010 §4.1)."""
        if self.show_projects is not None:
            return self.show_projects
        return self.company_override(company).show_projects is not False

    def company_name(self, company: Company) -> str:
        """The name in the resume's language: the English one when set, else the Russian
        (spec 033 §3)."""
        en = (company.name_en or "").strip()
        return en if self.lang == "en" and en else company.name

    def companies(self) -> list[tuple[Company, list[str]]]:
        by_id = {c.id: c for c in self.p.companies}
        order = [by_id[i] for i in dict.fromkeys(self.o.company_order or []) if i in by_id]
        rest = [c for c in self.p.companies if c not in order]
        order += sorted(rest, key=lambda c: c.start, reverse=True)
        out = []
        for company in order:
            ref = f"companies.{company.id}"
            included = self.company_included(company)
            self.elements[ref] = ElementState(included=included, auto=not company.off_by_default)
            if not included:
                continue
            out.append((company, self.stack(company)))
        return out

    def position(self, company: Company, ref: str) -> str:
        """The variant's own text, else its chosen position, else the company's first (spec 031
        §4.2)."""
        override = self.company_override(company)
        key = f"{ref}.position"
        if override.position_text is not None and not override.position_text.empty:
            self.choices[key] = "own"
            return self.t(override.position_text, ref, "должность")
        chosen = next((p for p in company.positions if p.id == override.position), None)
        if override.position is not None and chosen is None:
            self.issue("error", f"orphan:{key}", "выбрана удалённая должность")
        chosen = chosen or (company.positions[0] if company.positions else None)
        if chosen is None:
            self.issue("error", ref, "у компании нет должности")
            return ""
        self.choices[key] = chosen.id
        return self.t(chosen.title, ref, "должность")

    @staticmethod
    def wording(
        achievement: Achievement, own: AchievementOverride | None
    ) -> tuple[str, Text, list[str], bool]:
        """The variant's own text (with the main skills), else its chosen wording, else the main
        one (spec 031 §3.3, §4.3): the choice, the text, the skills, whether the chosen is gone."""
        if own is not None and own.text is not None and not own.text.empty:
            return "own", own.text, achievement.skills, False
        chosen = own.wording if own is not None else None
        if chosen is not None and chosen != MAIN_WORDING:
            found = next((w for w in achievement.wordings if w.id == chosen), None)
            if found is not None:
                return found.id, found.text, found.skills, False
            return MAIN_WORDING, achievement.text, achievement.skills, True
        return MAIN_WORDING, achievement.text, achievement.skills, False

    @staticmethod
    def achievement_auto(
        achievement: Achievement,
        skills: list[str],
        hidden_by: set[str],
        excluded_projects: set[str],
    ) -> bool:
        if achievement.project in excluded_projects:
            return False
        return not (skills and all(key(s) in hidden_by for s in skills))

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
        show_projects = self.company_shows_projects(company)  # per company (spec 010 §5)
        for project in company.projects:
            pref = f"{ref}.projects.{project.id}"
            own_project = (override.projects or {}).get(project.id)
            manual = own_project.include if own_project else None
            # Off by default — as if excluded by hand, until included (spec 009 §3.1).
            if not _included(manual, project.off_by_default):
                excluded_projects.add(project.id)
            included = show_projects and project.id not in excluded_projects
            auto = show_projects and not project.off_by_default
            self.elements[pref] = ElementState(included=included, auto=auto)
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
            choice, text, skills, gone = self.wording(achievement, own)
            auto = not achievement.off_by_default and self.achievement_auto(
                achievement, skills, hidden_by, excluded_projects
            )
            included = own.include if own and own.include is not None else auto
            self.elements[aref] = ElementState(included=included, auto=auto)
            if not included:
                continue
            self.choices[aref] = choice
            if gone:
                self.issue("error", f"orphan:{aref}.wording", "выбрана удалённая формулировка")
            achievements.append(
                RItem(
                    id=achievement.id,
                    text=self.t(text, aref, "достижение"),
                    project=achievement.project,
                )
            )
            for skill in skills:
                if key(skill) not in stack_keys:
                    self.issue("error", aref, f"технология «{skill}» не в стеке компании")
        if not achievements:
            self.issue("warning", ref, f"у компании «{company.name}» нет достижений")
        groups = [
            RProjectGroup(project=p, achievements=[a for a in achievements if a.project == p.id])
            for p in projects
        ]
        shown = {p.id for p in projects}
        shown_stack = [s for s in stack if not self.option(s, "hide_in_stacks")]
        return RCompany(
            id=company.id,
            name=self.company_name(company),
            location=self.location(company.location, ref),
            position=self.position(company, ref),
            dates=f"{start} – {end}",
            projects=projects,
            achievements=achievements,
            groups=groups,
            ungrouped=[a for a in achievements if a.project not in shown],
            stack=[self.label(s) for s in shown_stack],
            stack_names=shown_stack,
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
        in_category = {key(s) for c in self.categories for s in c.skills}
        for skill in unmentioned:
            if key(skill) not in in_category:
                self.issue("warning", f"skills.{skill}", f"у навыка «{skill}» нет категории")
        groups = []
        seen: dict[str, str] = {}  # shown name → skill, for repeats
        for category in self.categories:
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
        for cid in orphan_groups(self.p.skill_categories, self.o):
            self.issue(
                "error", f"orphan:skill_categories.{cid}", "переопределение удалённой группы"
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
            include = _included(own_item.include if own_item else None, item.off_by_default)
            self.elements[ref] = ElementState(included=include, auto=not item.off_by_default)
            if not include:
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
            shown = _included(own.include if own else None, language.off_by_default)
            self.elements[ref] = ElementState(included=shown, auto=not language.off_by_default)
            if not shown:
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

        about = self.o.about if self.o.about and not self.o.about.empty else self.p.about
        title = self.o.title if self.o.title and not self.o.title.empty else self.p.title
        name = self.t(self.p.name, "name", "имя")
        title_text = self.t(title, "title", "заголовок")
        layout = self.o.layout
        breaks = (layout.section_breaks if layout else None) or {}
        labels = {k: self.t(v, f"labels.{k}", f"подпись «{k}»") for k, v in self.p.labels.items()}
        cv = ResolvedCv(
            lang=self.lang,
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
                    lang=self.lang,
                ),
                max_pages=layout.max_pages if layout else None,
                section_breaks={k: v for k, v in breaks.items() if v},
                template=(layout and layout.template) or DEFAULT_TEMPLATE,
                markdown_template=(layout and layout.markdown_template)
                or DEFAULT_MARKDOWN_TEMPLATE,
                text_template=(layout and layout.text_template) or DEFAULT_TEXT_TEMPLATE,
                group_by_project=bool(layout and layout.group_by_project) and self.any_projects(),
            ),
        )
        return Resolution(cv=cv, issues=self.issues, elements=self.elements, choices=self.choices)


def resolve(
    profile: Profile,
    overrides: dict[str, Any],
    registry: Registry,
    today: date,
    show_projects: bool | None = None,
    lang: Lang | None = None,
) -> Resolution:
    """`overrides` — the merged chain (`model.merge`). `show_projects` forces the setting for every
    company (text outputs pass `True`, spec 010 §4.1); `None` reads each company's own. `lang`
    builds the resume in another language than the variant's (spec 033 §4, §5)."""
    return _Resolver(profile, overrides, registry, today, show_projects, lang).resolve()

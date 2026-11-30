"""Feed queries: filters on the position's metadata (spec 006 §3.4), FTS, dedup by position,
cursor paging (spec §8)."""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field
from sqlalchemy import (
    ColumnElement,
    Select,
    and_,
    case,
    cast,
    false,
    func,
    literal,
    literal_column,
    or_,
    select,
    true,
    tuple_,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import aliased
from sqlalchemy.sql.selectable import LateralFromClause
from sqlalchemy.types import Numeric, Text

from vacancy_aggregator.companies.registry import (
    company_text,
    group_norm,
    norm_of,
    norms_of_companies,
    vacancy_norm,
)
from vacancy_aggregator.config.models import HideReason
from vacancy_aggregator.db.models import (
    Application,
    CompanyName,
    Source,
    Vacancy,
    VacancyGroup,
    VacancyRevision,
)
from vacancy_aggregator.domain import publications
from vacancy_aggregator.domain.skill_match import position_match
from vacancy_aggregator.fields import ENGLISH_LEVELS
from vacancy_aggregator.matching.query import Node, compile_query, parse_query, rank_expression
from vacancy_aggregator.places import current_places

Sort = Literal["published", "first_seen", "last_published", "relevance", "priority", "match"]
# Fields with «не задано» (spec §8.2); list fields OR it with the selected values.
LIST_FIELDS = (
    "company",
    "place",
    "work_format",
    "remote_country",
    "employment",
    "seniority",
    "specialization",
    "skills",
    "tags",
    "language",
    "priority",
)
MissingField = Literal[
    "place",
    "work_format",
    "remote_country",
    "employment",
    "seniority",
    "specialization",
    "skills",
    "tags",
    "priority",
    "company",
    "salary",
    "salary_currency",
    "english_level",
    "language",
    "experience_min",
    "published_at",
    "last_published_at",
]
# List fields with «строго»: the value set equals the selected one (spec §8.2).
StrictField = Literal[
    "work_format",
    "employment",
    "seniority",
    "specialization",
    "skills",
    "tags",
    "language",
    "group_source",
]
# List fields with «исключить»: none of the selected values (spec §8.2).
ExcludeField = Literal[
    "company",
    "contacts",
    "place",
    "work_format",
    "remote_country",
    "employment",
    "seniority",
    "specialization",
    "skills",
    "tags",
    "language",
    "priority",
    "group_source",
]
# Metadata fields with «только подтверждённые» (spec §8.2).
ConfirmedField = Literal[
    "company",
    "place",
    "work_format",
    "remote_country",
    "employment",
    "seniority",
    "specialization",
    "skills",
    "tags",
    "salary",
    "salary_currency",
    "english_level",
    "language",
    "experience_min",
]
_EMPTY_JSON = ("'null'::jsonb", """'""'::jsonb""", "'[]'::jsonb")
# The position's values (spec 006 §3.4); confirmed ones — spec §5.3, 006 §3.4.
MD = VacancyGroup.merged
CONFIRMED_MD = VacancyGroup.confirmed_metadata


_ROUTE_RESOLVED = {"extra", "expired_on", "rank_by", "rank_document"}


class FeedQuery(BaseModel):
    """Feed filters as query parameters (spec §8.2). `extra` items are `key:value`."""

    source_id: str | None = None
    platform: str | None = None
    dedup: bool | None = None
    q: str | None = None
    q_in: Literal["title", "text"] | None = None  # where `q` searches; none — everywhere (B73)
    company: list[int] = []  # company ids (spec 021 §4.1)
    salary_min: float | None = None
    salary_max: float | None = None
    currency: str | None = None
    place: list[str] = []  # nodes of the places registry (spec 022 §4.1)
    work_format: list[str] = []
    remote_country: list[str] = []  # countries and regions of remote work (spec 043)
    employment: list[str] = []
    seniority: list[str] = []
    english_min: str | None = None
    language: list[str] = []  # of the text (spec 030 §6.2)
    experience_min: float | None = None
    experience_max: float | None = None
    specialization: list[str] = []
    skills: list[str] = []
    tags: list[str] = []
    contacts: list[str] = []  # contact values, case and edge spaces ignored (spec §8.2, #188)
    has_contacts: bool | None = None
    contacts_email: Literal["any", "only", "other"] | None = None  # e-mail / only / not only
    priority: list[int] = []
    has_application: bool | None = None
    applied_to_company: bool | None = None
    stage: list[str] = []
    outcome: list[str] = []  # "none": no outcome yet
    published_from: datetime | None = None
    published_to: datetime | None = None
    last_published_from: datetime | None = None  # spec 048 §4.3: the position's last publication
    last_published_to: datetime | None = None
    only_overrides: bool = False
    edited: bool = False  # spec 028 §4.2
    linked: bool | Literal["pending"] | None = None
    group_source: list[str] = []  # sources of the position's vacancies (spec §8.2, #229)
    missing: list[MissingField | Literal["match"]] = []  # "match": no score (spec 011 §6.7)
    strict: list[StrictField] = []
    exclude: list[ExcludeField] = []
    confirmed: list[ConfirmedField] = []
    # Spec 029 §6.1: `show_hidden=true` of old links and saved filters means `visibility=all`.
    visibility: Literal["visible", "hidden", "all"] = "visible"
    show_hidden: bool | None = None
    returned: bool = False
    hidden_auto: bool = False  # spec 030 §7
    notes: Literal["has", "none"] | None = None
    hide_reasons: list[HideReason] = []
    show_archived: bool = True
    show_outcome: bool = True  # false — without positions whose application has an outcome
    extra: list[str] = []
    expired_on: date | None = None  # positions expired that day (spec 014 §5.2)
    match_min: int | None = Field(None, ge=0, le=100)  # the skill match range (spec 011 §6.7)
    match_max: int | None = Field(None, ge=0, le=100)
    rank_by: int | None = None  # a resume variant; none — the profile (spec 011 §6.3)
    rank_document: int | None = None  # a TeX document, instead of a variant (spec 020 §5.1)

    def to_filters(self) -> FeedFilters:
        """Without what the route resolves: `expired_on` (it needs the settings) and «my
        skills» the match range is scored by (spec 011 §6.8)."""
        data = self.model_dump(include=set(FeedQuery.model_fields) - _ROUTE_RESOLVED)
        if data.pop("show_hidden") and self.visibility == "visible":
            data["visibility"] = "all"
        data["missing"] = [m for m in self.missing if m != "match"]
        data["match_none"] = "match" in self.missing
        extra = dict(item.split(":", 1) for item in self.extra if ":" in item)
        return FeedFilters(**data, extra=extra)


@dataclass
class FeedFilters:
    source_id: str | None = None
    platform: str | None = None
    dedup: bool | None = None  # default: on for the common feed, off for a source feed
    q: str | None = None
    q_in: Literal["title", "text"] | None = None  # where to search; none — everywhere (B73)
    company: list[int] = field(default_factory=list)  # company ids of the registry (spec 021)
    salary_min: float | None = None
    salary_max: float | None = None
    currency: str | None = None
    place: list[str] = field(default_factory=list)  # nodes of the places registry (spec 022)
    work_format: list[str] = field(default_factory=list)
    remote_country: list[str] = field(default_factory=list)  # spec 043
    employment: list[str] = field(default_factory=list)
    seniority: list[str] = field(default_factory=list)
    english_min: str | None = None
    language: list[str] = field(default_factory=list)  # of the text (spec 030 §6.2)
    experience_min: float | None = None  # range over `experience_min`, years
    experience_max: float | None = None
    specialization: list[str] = field(default_factory=list)
    skills: list[str] = field(default_factory=list)  # by name
    tags: list[str] = field(default_factory=list)
    contacts: list[str] = field(default_factory=list)  # spec §8.2, #188
    has_contacts: bool | None = None
    contacts_email: Literal["any", "only", "other"] | None = None  # e-mail / only / not only
    priority: list[int] = field(default_factory=list)
    has_application: bool | None = None
    applied_to_company: bool | None = None  # spec 021 §4.3
    stage: list[str] = field(default_factory=list)
    outcome: list[str] = field(default_factory=list)  # "none": applied, no outcome yet
    published_from: datetime | None = None
    published_to: datetime | None = None
    last_published_from: datetime | None = None  # spec 048 §4.3
    last_published_to: datetime | None = None
    only_overrides: bool = False
    edited: bool = False  # edited by the employer (spec 028 §4.2)
    linked: bool | Literal["pending"] | None = None  # in a group; pending: to confirm (004)
    group_source: list[str] = field(default_factory=list)  # §8.2, #229
    missing: list[MissingField] = field(default_factory=list)  # «не задано»
    strict: list[StrictField] = field(default_factory=list)  # «строго»
    exclude: list[ExcludeField] = field(default_factory=list)  # «исключить»
    confirmed: list[ConfirmedField] = field(default_factory=list)  # «только подтверждённые»
    # Spec 029 §6: visible / hidden / all positions, returned ones, notes, hiding reasons.
    visibility: Literal["visible", "hidden", "all"] = "visible"
    returned: bool = False
    hidden_auto: bool = False  # hidden by the collector for the language (spec 030 §7)
    notes: Literal["has", "none"] | None = None
    hide_reasons: list[str] = field(default_factory=list)
    show_archived: bool = True
    show_outcome: bool = True  # false — without positions whose application has an outcome
    extra: dict[str, str] = field(default_factory=dict)  # extra.<key> contains value
    # Only these positions; set by the API from `expired_on` (spec 014 §5.2).
    group_ids: list[int] | None = None
    # The skill match range (spec 011 §6.7): bounds included; `match_none` — only without a
    # score. Applied by the database (§6.8) against `mine`, set by the API: «my skills» to score
    # by; empty — no scores, so the range is not applied.
    match_min: int | None = None
    match_max: int | None = None
    match_none: bool = False
    mine: dict[str, float | None] = field(default_factory=dict)
    match_floor: float = 0.0  # `floor` of the score (spec 011 §6.2, «few skills»)

    @property
    def filters_by_match(self) -> bool:
        ranged = self.match_none or self.match_min is not None or self.match_max is not None
        return ranged and bool(self.mine)

    @property
    def deduplicated(self) -> bool:
        return self.dedup if self.dedup is not None else self.source_id is None

    def parsed_query(self) -> Node | None:
        return parse_query(self.q) if self.q else None

    def search_vector(self) -> ColumnElement[Any]:
        """The vector the query runs on: the title (weight A), the text (B) or both (spec §8.2)."""
        if self.q_in is None:
            return Vacancy.search_vector  # type: ignore[return-value]
        weights: ColumnElement[str] = literal_column("'{a}'" if self.q_in == "title" else "'{b}'")
        return func.ts_filter(Vacancy.search_vector, weights)

    def search_texts(self) -> list[ColumnElement[str]]:
        """Where `"exact"` terms look — the fields `search_vector` covers."""
        return search_texts(self.q_in)


def search_texts(q_in: Literal["title", "text"] | None = None) -> list[ColumnElement[str]]:
    """The effective title and description, as in `SEARCH_VECTOR_SQL`."""
    title: ColumnElement[str] = func.coalesce(
        Vacancy.manual_metadata["title"].astext, Vacancy.title
    )
    text: ColumnElement[str] = func.coalesce(
        Vacancy.manual_metadata["description_text"].astext, Vacancy.description_text, ""
    )
    return {"title": [title], "text": [text], None: [title, text]}[q_in]


def _any_of(md: Any, key: str, values: list[str]) -> ColumnElement[bool]:
    """Array field contains any value, or scalar field equals any value."""
    arr = cast(values, ARRAY(Text))
    return or_(md[key].op("?|")(arr), md[key].astext.in_(values))


# An e-mail inside a contact value (spec §8.2, #188): "@username", phones and links are not.
_EMAIL_IN_CONTACT = r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"


def _contacts(md: Any) -> Any:
    """The contact values (a scalar contact counts as a list of one)."""
    node = md["contacts"]
    return func.jsonb_array_elements_text(
        case((func.jsonb_typeof(node) == "array", node), else_=func.jsonb_build_array(node))
    ).table_valued("value")


def _contacts_count(md: Any) -> ColumnElement[Any]:
    """How many non-empty contacts the position has; a missing value is none."""
    contacts = _contacts(md)
    return (
        select(func.count())
        .select_from(contacts)
        .where(func.btrim(contacts.c.value) != "")
        .scalar_subquery()
    )


def _contact_exists(md: Any, condition: Any) -> ColumnElement[bool]:
    """Some contact value matches `condition`."""
    contacts = _contacts(md)
    return select(literal(1)).select_from(contacts).where(condition(contacts.c.value)).exists()


def _exactly(md: Any, key: str, values: list[str]) -> ColumnElement[bool]:
    """The field's value set (a scalar is a set of one; skills by name) equals `values`."""
    path = "$[*].name" if key == "skills" else "$[*]"  # lax mode wraps a scalar into an array
    have = func.jsonb_path_query_array(md[key], literal_column(f"'{path}'::jsonpath"))
    want = literal(values, JSONB)
    return and_(have.op("@>")(want), have.op("<@")(want))


def _company_in(md: Any, company_ids: list[int]) -> ColumnElement[bool]:
    """The position's company is one of these: every spelling of it matches (spec 021 §4.1)."""
    return norm_of(company_text(md)).in_(norms_of_companies(company_ids))


def applied_to_company() -> ColumnElement[bool]:
    """Another position of the vacancy's company has an application (spec 021 §4.3)."""
    owner = aliased(Vacancy)
    theirs = aliased(CompanyName)
    mine = aliased(CompanyName)
    return (
        select(Application.id)
        .join(owner, owner.id == Application.vacancy_id)
        .join(theirs, theirs.norm == vacancy_norm(owner))
        .join(mine, mine.company_id == theirs.company_id)
        .where(mine.norm == group_norm(), owner.group_id != Vacancy.group_id)
        .exists()
    )


def _number(md: Any, key: str) -> ColumnElement[Any]:
    return cast(func.nullif(md[key].astext, ""), Numeric)


def group_application() -> Select[Any]:
    """Applications of the vacancy's position (spec 002 §3 p.8); add `.exists()`."""
    owner = aliased(Vacancy)
    return (
        select(Application.id)
        .join(owner, owner.id == Application.vacancy_id)
        .where(owner.group_id == Vacancy.group_id)
    )


def group_pending() -> ColumnElement[bool]:
    """The vacancy's position has an unconfirmed auto link (spec 004 §3.3)."""
    member = aliased(Vacancy)
    return (
        select(member.id).where(member.group_id == Vacancy.group_id, member.link_pending).exists()
    )


def is_linked() -> ColumnElement[bool]:
    """The vacancy's position has other vacancies."""
    member = aliased(Vacancy)
    return (
        select(member.id).where(member.group_id == Vacancy.group_id, member.id != Vacancy.id)
    ).exists()


def group_source_in(sources: list[str]) -> ColumnElement[bool]:
    """The position has a vacancy from one of these sources (spec §8.2, #229)."""
    member = aliased(Vacancy)
    return (
        select(member.id)
        .where(member.group_id == Vacancy.group_id, member.source_id.in_(sources))
        .exists()
    )


def group_source_exact(sources: list[str]) -> ColumnElement[bool]:
    """The position's sources are exactly these: each is present, no other (spec §8.2, #229)."""
    selected = set(sources)
    member = aliased(Vacancy)
    outside = (
        select(member.id)
        .where(member.group_id == Vacancy.group_id, member.source_id.notin_(selected))
        .exists()
    )
    return and_(*(group_source_in([source]) for source in selected), ~outside)


def edited_by_employer() -> ColumnElement[bool]:
    """A vacancy of the position has an employer's edit (spec 028 §2, §4.2)."""
    member = aliased(Vacancy)
    return (
        select(VacancyRevision.id)
        .join(member, member.id == VacancyRevision.vacancy_id)
        .where(VacancyRevision.edited, member.group_id == Vacancy.group_id)
        .exists()
    )


def position_hidden() -> ColumnElement[bool]:
    """The vacancy's position is hidden, for queries without a join to it (spec 006 §2)."""
    return select(VacancyGroup.hidden).where(VacancyGroup.id == Vacancy.group_id).scalar_subquery()


def is_group_representative() -> ColumnElement[bool]:
    """The position's canonical vacancy: one card per position (spec §7)."""
    return Vacancy.id == VacancyGroup.canonical_vacancy_id


def _is_missing(field: str) -> ColumnElement[bool]:
    """Absent, null, empty string or empty list (spec §8.2 «не задано»)."""
    if field == "priority":
        return VacancyGroup.priority.is_(None)
    if field == "published_at":
        return publications.first_missing()
    if field == "last_published_at":
        return publications.last_missing()
    if field == "salary":
        return and_(_is_missing("salary_from"), _is_missing("salary_to"))
    value = MD[field]
    return or_(value.is_(None), value.in_([literal_column(e) for e in _EMPTY_JSON]))


def _field_conditions(f: FeedFilters) -> list[ColumnElement[bool]]:
    """Filters by field; with «не задано» (`missing`) a list field also matches a missing value,
    a text or range field matches only it; «исключить» (`exclude`) negates a list field's
    selection, a missing value passing unless «не задано» is selected too; «только
    подтверждённые» (`confirmed`) matches the selection against confirmed values only, while
    «не задано» stays on the effective value (spec §8.2)."""
    by_field: dict[str, list[ColumnElement[bool]]] = {}

    def md(name: str) -> Any:
        return CONFIRMED_MD if name in f.confirmed else MD

    def add(name: str, condition: ColumnElement[bool]) -> None:
        by_field.setdefault(name, []).append(condition)

    if f.company:
        add("company", _company_in(md("company"), f.company))
    # Contacts have no «только подтверждённые»: the field is always the effective value (#188).
    if f.has_contacts is not None:
        count = _contacts_count(MD)
        add("contacts", count > 0 if f.has_contacts else count == 0)
    if f.contacts_email is not None:

        def is_email(value: Any) -> Any:
            return value.op("~*")(_EMAIL_IN_CONTACT)

        def is_not_email(value: Any) -> Any:
            return and_(func.btrim(value) != "", ~value.op("~*")(_EMAIL_IN_CONTACT))

        if f.contacts_email == "any":
            add("contacts", _contact_exists(MD, is_email))
        elif f.contacts_email == "only":  # at least one contact, no other way to reach out
            add("contacts", and_(_contacts_count(MD) > 0, ~_contact_exists(MD, is_not_email)))
        else:  # not only e-mails: at least one contact is something else (#208)
            add("contacts", _contact_exists(MD, is_not_email))
    if f.contacts:
        wanted = [value.strip().lower() for value in f.contacts]

        def is_wanted(value: Any) -> Any:
            return func.lower(func.btrim(value)).in_(wanted)

        add("contacts", _contact_exists(MD, is_wanted))
    if f.salary_min is not None:
        salary = md("salary")
        upper = func.coalesce(_number(salary, "salary_to"), _number(salary, "salary_from"))
        add("salary", upper >= f.salary_min)
    if f.salary_max is not None:
        salary = md("salary")
        lower = func.coalesce(_number(salary, "salary_from"), _number(salary, "salary_to"))
        add("salary", lower <= f.salary_max)
    if f.currency:
        add("salary_currency", md("salary_currency")["salary_currency"].astext == f.currency)
    if f.place:  # a country matches its cities too (spec 022 §4.1)
        places = current_places()
        expanded = list(dict.fromkeys(n for v in f.place for n in places.expand(v)))
        add("place", _any_of(md("place"), "place", expanded))
    for key in (
        "work_format",
        "remote_country",
        "employment",
        "seniority",
        "specialization",
        "tags",
        "language",
    ):
        values = getattr(f, key)
        if values:
            match = _exactly if key in f.strict else _any_of
            add(key, match(md(key), key, values))
    if f.skills and "skills" in f.strict:
        add("skills", _exactly(md("skills"), "skills", f.skills))
    elif f.skills:  # skills are objects: [{"name": ...}, ...]
        skills = md("skills")["skills"]
        add("skills",
            or_(*(skills.op("@>")(func.jsonb_build_array(func.jsonb_build_object("name", s)))
                  for s in f.skills))
        )  # fmt: skip
    if f.experience_min is not None:
        add("experience_min", _number(md("experience_min"), "experience_min") >= f.experience_min)
    if f.experience_max is not None:
        add("experience_min", _number(md("experience_min"), "experience_min") <= f.experience_max)
    if f.english_min:
        levels = list(ENGLISH_LEVELS[ENGLISH_LEVELS.index(f.english_min) :])
        add("english_level", md("english_level")["english_level"].astext.in_(levels))
    if f.priority:
        add("priority", VacancyGroup.priority.in_(f.priority))
    if f.published_from:
        add("published_at", publications.first_platform() >= f.published_from)
    if f.published_to:
        add("published_at", publications.first_platform() <= f.published_to)
    if f.last_published_from:
        add("last_published_at", publications.last_platform() >= f.last_published_from)
    if f.last_published_to:
        add("last_published_at", publications.last_platform() <= f.last_published_to)

    c: list[ColumnElement[bool]] = []
    for name in set(by_field) | set(f.missing):
        conds = by_field.get(name, [])
        if name in f.exclude:
            # NULL (no value) must pass the negation, not drop the row.
            c.extend(~func.coalesce(cond, false()) for cond in conds)
            if name in f.missing:
                c.append(~_is_missing(name))
        elif name not in f.missing:
            c.extend(conds)
        elif conds and name in LIST_FIELDS:
            c.append(or_(_is_missing(name), *conds))
        else:
            c.append(_is_missing(name))
    return c


def conditions(f: FeedFilters) -> list[ColumnElement[bool]]:
    c: list[ColumnElement[bool]] = []
    if f.source_id:
        c.append(Vacancy.source_id == f.source_id)
    if f.platform:
        c.append(Source.platform == f.platform)
    if (node := f.parsed_query()) is not None:
        c.append(compile_query(node, f.search_vector(), f.search_texts()))
    c.extend(_field_conditions(f))
    application = group_application()
    if f.has_application is not None:
        c.append(application.exists() if f.has_application else ~application.exists())
    if f.applied_to_company is not None:
        c.append(applied_to_company() if f.applied_to_company else ~applied_to_company())
    if f.stage:
        c.append(application.where(Application.stage.in_(f.stage)).exists())
    if f.outcome:
        outcomes = [o for o in f.outcome if o != "none"]
        c.append(
            application.where(
                or_(
                    Application.outcome.in_(outcomes),
                    Application.outcome.is_(None) if "none" in f.outcome else false(),
                )
            ).exists()
        )
    if not f.show_outcome:
        c.append(~application.where(Application.outcome.is_not(None)).exists())
    if f.linked == "pending":
        c.append(group_pending())
    elif f.linked is not None:
        c.append(is_linked() if f.linked else ~is_linked())
    if f.group_source:  # the position's sources (spec §8.2, #229)
        inside = group_source_in(f.group_source)
        exact = group_source_exact(f.group_source)
        strict = "group_source" in f.strict
        if "group_source" in f.exclude:
            # «строго» + «исключить» hides only the exact set, as the metadata lists do.
            c.append(~(exact if strict else inside))
        else:
            c.append(exact if strict else inside)
    if f.edited:
        c.append(edited_by_employer())
    if f.only_overrides:
        c.append(Vacancy.manual_metadata != literal_column("'{}'::jsonb"))
    # Groups to confirm include hidden ones: a wrong auto link to a hidden vacancy hides the new
    # one, which must still be found to be rejected (spec 004 §4).
    if f.linked != "pending":
        if f.visibility == "visible":
            c.append(VacancyGroup.hidden.is_(False))
        elif f.visibility == "hidden":
            c.append(VacancyGroup.hidden.is_(True))
    if f.returned:
        c.append(VacancyGroup.returned_at.is_not(None))
    if f.hidden_auto:
        c.append(VacancyGroup.hidden_auto.is_(True))
    if f.notes is not None:
        blank = func.btrim(VacancyGroup.notes) == ""
        c.append(~blank if f.notes == "has" else blank)
    if f.hide_reasons:
        c.append(VacancyGroup.hide_reasons.overlap(f.hide_reasons))
    if not f.show_archived:
        c.append(Vacancy.is_archived.is_(False))
    for key, value in f.extra.items():
        c.append(MD[key].astext.ilike(f"%{value}%"))
    if f.group_ids is not None:
        c.append(Vacancy.group_id.in_(f.group_ids) if f.group_ids else false())
    if f.deduplicated:
        c.append(is_group_representative())
    return c


def base_select(
    f: FeedFilters, *columns: Any, match: LateralFromClause | None = None
) -> Select[Any]:
    """The filtered vacancies. The score (spec 011 §6.8) is joined when the match range is set
    or the caller passes `match` (`skill_match.match_of`) to read its columns."""
    stmt = (
        select(*columns)
        .select_from(Vacancy)
        .join(Source, Source.id == Vacancy.source_id)
        .join(VacancyGroup, VacancyGroup.id == Vacancy.group_id)
        .where(and_(true(), *conditions(f)))
    )
    if match is None and f.filters_by_match:
        match = position_match(f.mine, f.match_floor)
    if match is not None:
        stmt = stmt.join(match, true(), isouter=True)
        if f.filters_by_match:
            stmt = stmt.where(_in_match_range(f, match.c.score))
    return stmt


def _in_match_range(f: FeedFilters, score: Any) -> ColumnElement[bool]:
    """Spec 011 §6.7: «не задано» — only without a score, a range — only scored, bounds
    included."""
    if f.match_none:
        return score.is_(None)
    c = [score.is_not(None)]
    if f.match_min is not None:
        c.append(score >= f.match_min)
    if f.match_max is not None:
        c.append(score <= f.match_max)
    return and_(*c)


# --- cursor paging ----------------------------------------------------------------------------


def encode_cursor(data: dict[str, Any]) -> str:
    return base64.urlsafe_b64encode(json.dumps(data).encode()).decode()


def decode_cursor(cursor: str | None) -> dict[str, Any] | None:
    if not cursor:
        return None
    try:
        return json.loads(base64.urlsafe_b64decode(cursor.encode()))
    except (ValueError, json.JSONDecodeError):
        raise ValueError("invalid cursor") from None


def _sort_column(sort: Sort) -> Any:
    # Vacancies without a platform date sort as if published when first seen (spec 048 §3.3);
    # `published` is the position's first publication, `last_published` — its last (§4.2).
    if sort == "first_seen":
        return Vacancy.first_seen_at
    if sort == "last_published":
        return publications.last_published()
    return publications.first_published()


def paged_select(
    f: FeedFilters, sort: Sort, cursor: str | None, limit: int, ascending: bool = False
) -> tuple[Select[Any], Sort]:
    """`ascending` reverses the key and the date between equal keys; positions without
    a priority stay last either way (spec §8.1)."""
    node = f.parsed_query()
    if sort == "relevance" and node is None:
        sort = "published"
    pos = decode_cursor(cursor)

    def order(col: Any) -> Any:
        return col.asc() if ascending else col.desc()

    def after(left: Any, right: Any) -> ColumnElement[bool]:
        return left > right if ascending else left < right

    if sort == "relevance" and node is not None:
        rank = rank_expression(node, f.search_vector())
        stmt = base_select(f, Vacancy, rank.label("rank")).order_by(order(rank), order(Vacancy.id))
        offset = int(pos["o"]) if pos else 0
        return stmt.offset(offset).limit(limit + 1), sort
    key = _sort_column(sort)
    if sort == "priority":  # by priority, without one last, then newest first (spec 002 §4.2)
        prio = func.coalesce(VacancyGroup.priority, 6 if ascending else 0)  # priority is 1..5
        stmt = base_select(
            f, Vacancy, key.label("sort_key"), prio.label("prio"), literal(0.0).label("rank")
        )
        if pos:
            k = datetime.fromisoformat(pos["k"])
            stmt = stmt.where(
                after(tuple_(prio, key, Vacancy.id), tuple_(pos["p"], k, int(pos["id"])))
            )
        return stmt.order_by(order(prio), order(key), order(Vacancy.id)).limit(limit + 1), sort
    stmt = base_select(f, Vacancy, key.label("sort_key"), literal(0.0).label("rank"))
    if pos:
        k = datetime.fromisoformat(pos["k"])
        stmt = stmt.where(or_(after(key, k), and_(key == k, after(Vacancy.id, int(pos["id"])))))
    return stmt.order_by(order(key), order(Vacancy.id)).limit(limit + 1), sort


def match_select(f: FeedFilters, offset: int, limit: int, ascending: bool = False) -> Select[Any]:
    """A page sorted by the score (spec 011 §6.3, §6.8), one row more: by score, equal ones —
    newest published first (oldest when `ascending`); the ones without a score last either way.
    The database sorts and cuts it; `total` — of all the filtered ones, counted in the same pass
    (a separate count would score them all again). `f.mine` must not be empty."""
    match = position_match(f.mine, f.match_floor)
    key, score = _sort_column("published"), match.c.score

    def order(col: Any) -> Any:
        return col.asc() if ascending else col.desc()

    return (
        base_select(f, Vacancy.id, func.count().over().label("total"), match=match)
        .order_by(score.is_(None), order(score), order(key), order(Vacancy.id))
        .offset(offset)
        .limit(limit + 1)
    )


def next_cursor(rows: list[Any], sort: Sort, cursor: str | None, limit: int) -> str | None:
    if len(rows) <= limit:
        return None
    if sort == "relevance":
        pos = decode_cursor(cursor) or {"o": 0}
        return encode_cursor({"o": int(pos["o"]) + limit})
    last = rows[limit - 1]
    data = {"k": last.sort_key.isoformat(), "id": last.Vacancy.id}
    if sort == "priority":
        data["p"] = last.prio
    return encode_cursor(data)

"""The company registry in the database (spec 021 §2, §3).

A vacancy (a position) belongs to the company of the name whose `norm` equals
`va_company_norm(<its company>)` (plan §1): merging, splitting and renaming touch only the
registry, never vacancies.

Functions ending in `_sync` take a sync `Session` and use Core statements only, so that they
also run inside a flush (`db.models`); the async API wraps them with `run_sync`.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import (
    ColumnElement,
    bindparam,
    delete,
    exists,
    func,
    literal_column,
    or_,
    select,
    text,
    union_all,
    update,
)
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute, Session, aliased
from sqlalchemy.types import Text

from vacancy_aggregator.companies.names import find_duplicates, has_legal_form, key
from vacancy_aggregator.db.models import (
    Company,
    CompanyDistinctPair,
    CompanyName,
    Vacancy,
    VacancyGroup,
)
from vacancy_aggregator.db.session import rowcount


class CompanyError(Exception):
    """A registry action that cannot be done; `status` is the HTTP status for the API."""

    def __init__(self, message: str, status: int = 422) -> None:
        super().__init__(message)
        self.status = status


# --- SQL helpers ------------------------------------------------------------------------------


def norm_of(raw: Any) -> ColumnElement[str | None]:
    return func.va_company_norm(raw)


def company_text(metadata: InstrumentedAttribute[dict[str, Any]]) -> ColumnElement[str]:
    """`<metadata> ->> 'company'` with the key inline, not a bound parameter: so the expression
    indexes match and equal expressions are equal to Postgres (GROUP BY)."""
    return metadata.op("->>", return_type=Text)(literal_column("'company'"))


def vacancy_norm(vacancy: type[Vacancy] = Vacancy) -> InstrumentedAttribute[str | None]:
    """The norm of the vacancy's effective company (indexed: `ix_vacancies_company_norm`)."""
    return vacancy.company_norm


def group_norm(group: type[VacancyGroup] = VacancyGroup) -> ColumnElement[str | None]:
    """The norm of the position's merged company (indexed: `ix_vacancy_groups_company_norm`)."""
    return norm_of(company_text(group.merged))


def company_id_of(norm: InstrumentedAttribute[str | None]) -> ColumnElement[int]:
    """The company of a norm, NULL for an empty company or a name not in the registry yet."""
    return select(CompanyName.company_id).where(CompanyName.norm == norm).scalar_subquery()


def norms_of_companies(company_ids: Any) -> Any:
    """Norms of every name of the companies: `<norm> IN (...)` matches their vacancies."""
    return select(CompanyName.norm).where(CompanyName.company_id.in_(company_ids))


# --- attaching names (spec §3.1) --------------------------------------------------------------


def _norms_sync(session: Session, raws: list[str]) -> list[tuple[str, str]]:
    """`(raw, norm)` for non-empty raws, the database's norm (plan §1), order kept."""
    if not raws:
        return []
    rows = session.execute(
        text(
            "SELECT r, va_company_norm(r)"
            " FROM unnest(CAST(:raws AS text[])) WITH ORDINALITY AS t(r, i) ORDER BY i"
        ),
        {"raws": raws},
    ).all()
    return [(r, n) for r, n in rows if n]


def _company_by_key_sync(session: Session, name_key: str) -> int | None:
    """The company with most names of the key; equal — the older one (spec §3.1 p.2)."""
    return session.scalar(
        select(CompanyName.company_id)
        .where(CompanyName.key == name_key)
        .group_by(CompanyName.company_id)
        .order_by(func.count().desc(), CompanyName.company_id)
        .limit(1)
    )


def _add_name_sync(
    session: Session, company_id: int, raw: str, norm: str, origin: str = "auto"
) -> bool:
    inserted = session.scalar(
        pg_insert(CompanyName)
        .values(company_id=company_id, name=raw.strip(), norm=norm, key=key(raw), origin=origin)
        .on_conflict_do_nothing(index_elements=["norm"])
        .returning(CompanyName.id)
    )
    return inserted is not None


def _new_company_sync(session: Session, name: str) -> int:
    """A company named `name`; a company already named so (any case) is reused."""
    company_id = session.scalar(
        pg_insert(Company)
        .values(name=name)
        .on_conflict_do_nothing(index_elements=[func.lower(Company.name)])
        .returning(Company.id)
    )
    if company_id is None:
        company_id = session.scalar(
            select(Company.id).where(func.lower(Company.name) == name.lower())
        )
    assert company_id is not None
    return company_id


def ensure_sync(session: Session, raws: Iterable[Any]) -> int:
    """Attach spellings missing from the registry (spec §3.1); returns how many were added.
    The first raw of a norm is the name stored: callers order raws by preference."""
    wanted = [r.strip() for r in raws if isinstance(r, str) and r.strip()]
    pairs = _norms_sync(session, list(dict.fromkeys(wanted)))
    if not pairs:
        return 0
    known = set(
        session.scalars(select(CompanyName.norm).where(CompanyName.norm.in_({n for _, n in pairs})))
    )
    added = 0
    for raw, norm in pairs:
        if norm in known:
            continue
        known.add(norm)
        company_id = _company_by_key_sync(session, key(raw))
        if company_id is None:
            company_id = _new_company_sync(session, raw)
        added += _add_name_sync(session, company_id, raw, norm)
    return added


def _missing_sync(session: Session) -> list[str]:
    """Company spellings of vacancies and positions not in the registry: the most frequent
    first, equal — without a legal form (spec §6: that one becomes the canonical name)."""
    raws = union_all(
        select(func.btrim(company_text(Vacancy.effective_metadata)).label("raw")).where(
            vacancy_norm().is_not(None)
        ),
        select(func.btrim(company_text(VacancyGroup.merged)).label("raw")).where(
            group_norm().is_not(None)
        ),
    ).subquery()
    rows = session.execute(
        select(raws.c.raw, func.count())
        .where(~exists().where(CompanyName.norm == norm_of(raws.c.raw)))
        .group_by(raws.c.raw)
    ).all()
    return [r[0] for r in sorted(rows, key=lambda r: (-r[1], has_legal_form(r[0]), r[0]))]


def _used(norm: Any) -> ColumnElement[bool]:
    return or_(exists().where(vacancy_norm() == norm), exists().where(group_norm() == norm))


def cleanup_sync(session: Session) -> int:
    """Drop companies none of whose names is used, without manual names and notes (§3.3)."""
    name = aliased(CompanyName)
    garbage = select(Company.id).where(
        Company.notes == "",
        ~exists().where(name.company_id == Company.id, name.origin == "manual"),
        ~exists().where(name.company_id == Company.id, _used(name.norm)),
    )
    return rowcount(session.execute(delete(Company).where(Company.id.in_(garbage))))


def sync_all_sync(session: Session) -> tuple[int, int]:
    """Every missing spelling attached, garbage dropped: `(added, dropped)`."""
    added = ensure_sync(session, _missing_sync(session))
    return added, cleanup_sync(session)


async def sync_all(session: AsyncSession) -> tuple[int, int]:
    return await session.run_sync(sync_all_sync)


async def ensure(session: AsyncSession, raws: Iterable[Any]) -> int:
    return await session.run_sync(ensure_sync, list(raws))


# --- reading ----------------------------------------------------------------------------------


@dataclass
class Ref:
    """A company as vacancies show it."""

    id: int
    name: str
    notes: str


async def refs_of(session: AsyncSession, raws: Iterable[Any]) -> dict[str, Ref]:
    """Raw spelling → its company, for spellings in the registry."""
    wanted = list({r for r in raws if isinstance(r, str) and r.strip()})
    if not wanted:
        return {}
    pairs = await session.run_sync(_norms_sync, wanted)
    rows = await session.execute(
        select(CompanyName.norm, Company.id, Company.name, Company.notes)
        .join(Company, Company.id == CompanyName.company_id)
        .where(CompanyName.norm.in_({n for _, n in pairs}))
    )
    by_norm = {r[0]: Ref(id=r[1], name=r[2], notes=r[3]) for r in rows}
    return {raw: by_norm[norm] for raw, norm in pairs if norm in by_norm}


async def ids_matching(session: AsyncSession, values: Iterable[str]) -> list[int]:
    """Companies named so (canonical name) or having such a spelling (the feed filter)."""
    vals = [v.strip() for v in values if v.strip()]
    if not vals:
        return []
    norms = [n for _, n in await session.run_sync(_norms_sync, vals)]
    by_name = select(Company.id).where(func.lower(Company.name).in_([v.lower() for v in vals]))
    by_spelling = select(CompanyName.company_id).where(CompanyName.norm.in_(norms))
    return list(set(await session.scalars(by_name.union(by_spelling))))


async def ids_by_key(session: AsyncSession, query: str) -> list[int]:
    """Companies with a spelling of the query's key (search by any name, spec §4.1)."""
    k = key(query)
    if not k:
        return []
    return list(
        await session.scalars(select(CompanyName.company_id).where(CompanyName.key == k).distinct())
    )


# --- editing (spec §3.3) ----------------------------------------------------------------------


async def _get(session: AsyncSession, company_id: int) -> Company:
    company = await session.get(Company, company_id)
    if company is None:
        raise CompanyError("компания не найдена", 404)
    return company


async def rename(session: AsyncSession, company_id: int, name: str) -> Company:
    """The canonical name: one of its names or a new one, which becomes a manual name too."""
    company = await _get(session, company_id)
    name = " ".join(name.split())
    if not name:
        raise CompanyError("название не может быть пустым")
    other = await session.scalar(
        select(Company.id).where(func.lower(Company.name) == name.lower(), Company.id != company_id)
    )
    if other is not None:
        raise CompanyError("такое название уже у другой компании — объедините их", 409)
    norm = (await session.scalars(select(norm_of(bindparam("n", name, type_=Text))))).one()
    if not norm:
        raise CompanyError("после нормализации название стало пустым")
    owner = await session.scalar(select(CompanyName.company_id).where(CompanyName.norm == norm))
    if owner is not None and owner != company_id:
        raise CompanyError("такое написание у другой компании — объедините их", 409)
    if owner is None:
        await session.run_sync(lambda s: _add_name_sync(s, company_id, name, norm, "manual"))
    company.name = name
    await session.flush()
    return company


async def set_notes(session: AsyncSession, company_id: int, notes: str) -> Company:
    company = await _get(session, company_id)
    company.notes = notes
    await session.flush()
    return company


def merge_notes(a: str, b: str) -> str:
    """Notes of both (spec §4.2): A, an empty line, B."""
    return "\n\n".join(n for n in (a.strip(), b.strip()) if n)


async def merge(session: AsyncSession, into_id: int, from_id: int) -> Company:
    """Company `from_id` joins `into_id` (spec §3.3): its names and notes; it is gone."""
    if into_id == from_id:
        raise CompanyError("нельзя объединить компанию с самой собой")
    into = await _get(session, into_id)
    other = await _get(session, from_id)
    await session.execute(
        update(CompanyName)
        .where(CompanyName.company_id == from_id)
        .values(company_id=into_id, origin="manual")
    )
    # «Different» pairs of the absorbed company now are the merged one's.
    pairs = await session.execute(
        select(CompanyDistinctPair.a_id, CompanyDistinctPair.b_id).where(
            or_(CompanyDistinctPair.a_id == from_id, CompanyDistinctPair.b_id == from_id)
        )
    )
    moved = {
        tuple(sorted((into_id, b if a == from_id else a)))
        for a, b in pairs
        if into_id not in (a, b)
    }
    into.notes = merge_notes(into.notes, other.notes)
    await session.delete(other)
    await session.flush()
    if moved:
        await session.execute(
            pg_insert(CompanyDistinctPair)
            .values([{"a_id": a, "b_id": b} for a, b in moved])
            .on_conflict_do_nothing()
        )
    return into


async def split(session: AsyncSession, name_id: int) -> Company:
    """The spelling leaves for a company of its own; the pair is «different» (spec §3.3)."""
    name = await session.get(CompanyName, name_id)
    if name is None:
        raise CompanyError("имя не найдено", 404)
    old = await _get(session, name.company_id)
    rest = await session.scalar(
        select(func.count()).where(CompanyName.company_id == old.id, CompanyName.id != name_id)
    )
    if not rest:
        raise CompanyError("это единственное имя компании")
    title = name.name
    if title.lower() == old.name.lower():  # the canonical name leaves: take another one
        old.name = (
            await session.scalars(
                select(CompanyName.name)
                .where(CompanyName.company_id == old.id, CompanyName.id != name_id)
                .order_by(CompanyName.id)
                .limit(1)
            )
        ).one()  # `rest` above: there is another name
        await session.flush()
    company = Company(name=title)
    session.add(company)
    await session.flush()
    name.company_id = company.id
    name.origin = "manual"
    session.add(CompanyDistinctPair(a_id=min(old.id, company.id), b_id=max(old.id, company.id)))
    await session.flush()
    return company


async def mark_distinct(session: AsyncSession, a_id: int, b_id: int) -> None:
    if a_id == b_id:
        raise CompanyError("это одна компания")
    await _get(session, a_id)
    await _get(session, b_id)
    await session.execute(
        pg_insert(CompanyDistinctPair)
        .values(a_id=min(a_id, b_id), b_id=max(a_id, b_id))
        .on_conflict_do_nothing()
    )


# --- duplicates (spec §3.2) -------------------------------------------------------------------

_DUPLICATES_CACHE: dict[str, Any] = {}


async def duplicates(session: AsyncSession) -> list[tuple[int, int, str]]:
    """Pairs that may be one company, `(a, b, reason)`. Cached while the registry is the same:
    finding similar names over a thousand companies takes a couple of seconds."""
    import asyncio

    names: dict[int, list[str]] = {}
    for company_id, name in await session.execute(
        select(CompanyName.company_id, CompanyName.name).order_by(CompanyName.id)
    ):
        names.setdefault(company_id, []).append(name)
    distinct = {
        (a, b)
        for a, b in await session.execute(
            select(CompanyDistinctPair.a_id, CompanyDistinctPair.b_id)
        )
    }
    state = hash((tuple((k, tuple(v)) for k, v in sorted(names.items())), frozenset(distinct)))
    if _DUPLICATES_CACHE.get("state") != state:
        found = await asyncio.to_thread(find_duplicates, names, distinct)
        _DUPLICATES_CACHE.update(state=state, found=found)
    return [(a, b, reason) for (a, b), reason in _DUPLICATES_CACHE["found"].items()]


@dataclass
class ApplicationRow:
    company_id: int
    group_id: int
    vacancy_id: int
    title: str
    applied_at: Any
    stage: str
    outcome: str | None


async def applications_of(
    session: AsyncSession, company_ids: Iterable[int]
) -> list[ApplicationRow]:
    """Applications to vacancies of the companies, the latest first (spec 021 §4.3)."""
    from vacancy_aggregator.db.models import Application

    ids = list(set(company_ids))
    if not ids:
        return []
    rows = await session.execute(
        select(
            CompanyName.company_id,
            Vacancy.group_id,
            Vacancy.id,
            Vacancy.effective_title,
            Application.applied_at,
            Application.stage,
            Application.outcome,
        )
        .join(Vacancy, Vacancy.id == Application.vacancy_id)
        .join(CompanyName, CompanyName.norm == vacancy_norm())
        .where(CompanyName.company_id.in_(ids))
        .order_by(Application.applied_at.desc(), Application.id.desc())
    )
    return [ApplicationRow(*r) for r in rows]

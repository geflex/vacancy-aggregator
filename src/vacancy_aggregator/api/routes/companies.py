"""The company registry from the UI (spec 021 §5, §7)."""

from fastapi import APIRouter, HTTPException

from vacancy_aggregator.api.deps import SessionDep
from vacancy_aggregator.api.schemas import (
    CompanyApplication,
    CompanyDetail,
    CompanyDistinct,
    CompanyDuplicate,
    CompanyMerge,
    CompanyNameOut,
    CompanyOut,
    CompanyPatch,
)
from vacancy_aggregator.companies import registry
from vacancy_aggregator.domain import companies as domain

router = APIRouter(tags=["companies"])


def _error(exc: registry.CompanyError) -> HTTPException:
    return HTTPException(exc.status, str(exc))


def _changed() -> None:
    """The company filter lists canonical names: its cached facets are stale."""
    from vacancy_aggregator.api.routes.meta import _CACHE

    _CACHE.clear()


def _out(found: domain.CompanyCount) -> CompanyOut:
    return CompanyOut(
        id=found.company.id,
        name=found.company.name,
        notes=found.company.notes,
        names=[
            CompanyNameOut(
                id=n.name.id, name=n.name.name, origin=n.name.origin, vacancies=n.vacancies
            )
            for n in found.names
        ],
        vacancies=found.vacancies,
        applications=found.applications,
    )


async def _companies(session: SessionDep, ids: set[int] | None = None) -> list[CompanyOut]:
    return [_out(c) for c in await domain.companies(session, ids)]


async def _detail(session: SessionDep, company_id: int) -> CompanyDetail:
    found, rows = await domain.detail(session, company_id)
    return CompanyDetail(
        **_out(found).model_dump(),
        applications_list=[
            CompanyApplication(
                vacancy_id=r.vacancy_id,
                title=r.title,
                applied_at=r.applied_at,
                stage=r.stage,
                outcome=r.outcome,
            )
            for r in rows
        ],
    )


@router.get("/companies", response_model=list[CompanyOut])
async def list_companies(session: SessionDep) -> list[CompanyOut]:
    await registry.sync_all(session)  # spellings written around the ORM, garbage (§3.3)
    return await _companies(session)


@router.get("/companies/duplicates", response_model=list[CompanyDuplicate])
async def duplicates(session: SessionDep) -> list[CompanyDuplicate]:
    pairs = await registry.duplicates(session)
    companies = {c.id: c for c in await _companies(session, {i for p in pairs for i in p[:2]})}
    order = {"translit": 0, "prefix": 1, "similar": 2}
    out = []
    for a, b, reason in pairs:
        if a not in companies or b not in companies:
            continue
        first, second = sorted((companies[a], companies[b]), key=lambda c: -c.vacancies)
        out.append(CompanyDuplicate(a=first, b=second, reason=reason))
    # Surest hints first, then the biggest companies.
    out.sort(key=lambda d: (order[d.reason], -(d.a.vacancies + d.b.vacancies), d.a.name))
    return out


@router.post("/companies/distinct", status_code=204)
async def distinct(session: SessionDep, body: CompanyDistinct) -> None:
    try:
        await registry.mark_distinct(session, body.a_id, body.b_id)
    except registry.CompanyError as exc:
        raise _error(exc) from exc


@router.get("/companies/{company_id}", response_model=CompanyDetail)
async def get_company(session: SessionDep, company_id: int) -> CompanyDetail:
    return await _detail(session, company_id)


@router.patch("/companies/{company_id}", response_model=CompanyDetail)
async def patch_company(session: SessionDep, company_id: int, body: CompanyPatch) -> CompanyDetail:
    try:
        if body.name is not None:
            await registry.rename(session, company_id, body.name)
        if body.notes is not None:
            await registry.set_notes(session, company_id, body.notes)
    except registry.CompanyError as exc:
        raise _error(exc) from exc
    _changed()
    return await _detail(session, company_id)


@router.post("/companies/{company_id}/merge", response_model=CompanyDetail)
async def merge(session: SessionDep, company_id: int, body: CompanyMerge) -> CompanyDetail:
    try:
        await registry.merge(session, company_id, body.from_id)
    except registry.CompanyError as exc:
        raise _error(exc) from exc
    _changed()
    return await _detail(session, company_id)


@router.post("/companies/names/{name_id}/split", response_model=CompanyDetail)
async def split(session: SessionDep, name_id: int) -> CompanyDetail:
    """The spelling leaves for a company of its own, which is returned."""
    try:
        company = await registry.split(session, name_id)
    except registry.CompanyError as exc:
        raise _error(exc) from exc
    _changed()
    return await _detail(session, company.id)

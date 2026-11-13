"""The company registry as the UI lists it (spec 021 §5, §7): companies with their names and
how many vacancies and applications each has."""

from collections import Counter
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.companies import registry
from vacancy_aggregator.db.models import Company, CompanyName
from vacancy_aggregator.domain.errors import NotFound


@dataclass
class NameCount:
    name: CompanyName
    vacancies: int


@dataclass
class CompanyCount:
    company: Company
    names: list[NameCount]
    applications: int

    @property
    def vacancies(self) -> int:
        return sum(n.vacancies for n in self.names)


async def companies(session: AsyncSession, ids: set[int] | None = None) -> list[CompanyCount]:
    """Companies (all, or `ids`) with their names and how many vacancies and applications."""
    stmt = select(Company).order_by(func.lower(Company.name))
    names = select(CompanyName).order_by(CompanyName.id)
    if ids is not None:
        stmt = stmt.where(Company.id.in_(ids))
        names = names.where(CompanyName.company_id.in_(ids))
    by_company: dict[int, list[CompanyName]] = {}
    for name in await session.scalars(names):
        by_company.setdefault(name.company_id, []).append(name)
    norms = [n.norm for ns in by_company.values() for n in ns]
    norm = registry.vacancy_norm().label("norm")
    per_norm = dict(
        (
            await session.execute(select(norm, func.count()).where(norm.in_(norms)).group_by(norm))
        ).all()
    )
    applications = Counter(
        a.company_id for a in await registry.applications_of(session, by_company)
    )
    return [
        CompanyCount(
            company=company,
            names=[NameCount(n, per_norm.get(n.norm, 0)) for n in by_company.get(company.id, [])],
            applications=applications[company.id],
        )
        for company in await session.scalars(stmt)
    ]


async def detail(
    session: AsyncSession, company_id: int
) -> tuple[CompanyCount, list[registry.ApplicationRow]]:
    """The company and its applications (`registry.applications_of` rows)."""
    found = await companies(session, {company_id})
    if not found:
        raise NotFound("компания не найдена")
    return found[0], await registry.applications_of(session, [company_id])

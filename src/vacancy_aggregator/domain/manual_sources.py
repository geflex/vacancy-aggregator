"""Custom platforms and manual feed assignment (spec 060)."""

from uuid import uuid4

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.config import Settings
from vacancy_aggregator.db.models import ExternalCv, Source, Vacancy
from vacancy_aggregator.domain.errors import Conflict, Invalid, NotFound
from vacancy_aggregator.domain.sources import CUSTOM_PREFIX, has_connector, platforms, sync_sources


async def _check_name(session: AsyncSession, body: str, current: str | None = None) -> str:
    # Serialize case-insensitive name checks, including concurrent creates.
    await session.execute(text("SELECT pg_advisory_xact_lock(hashtext('custom-source-names'))"))
    name = body.strip()
    names = await platforms(session)
    if (
        not name
        or name.casefold() == "вручную"
        or any(n.casefold() == name.casefold() for code, n in names.items() if code != current)
    ):
        raise Invalid("Введите непустое уникальное название площадки")
    return name


async def _custom(session: AsyncSession, source_id: str) -> Source:
    source = await session.get(Source, source_id, with_for_update=True)
    if not source:
        raise NotFound("Источник не найден")
    if not source.platform.startswith(CUSTOM_PREFIX):
        raise Invalid("Можно менять только кастомные источники")
    return source


async def create_manual_source(session: AsyncSession, body: str) -> Source:
    # Leading underscore is outside the allowed ID space of YAML sources.
    source = Source(
        id=f"_manual_{uuid4().hex}",
        platform=f"{CUSTOM_PREFIX}{uuid4().hex}",
        name=await _check_name(session, body),
    )
    session.add(source)
    await session.flush()
    return source


async def rename_manual_source(session: AsyncSession, source_id: str, body: str) -> Source:
    source = await _custom(session, source_id)
    source.name = await _check_name(session, body, source.platform)
    return source


async def delete_manual_source(session: AsyncSession, source_id: str) -> None:
    source = await _custom(session, source_id)
    if await session.scalar(select(Vacancy.id).where(Vacancy.source_id == source_id).limit(1)):
        raise Conflict("У источника есть вакансии")
    if await session.scalar(
        select(ExternalCv.id).where(ExternalCv.platform == source.platform).limit(1)
    ):
        raise Conflict("У площадки есть внешние резюме")
    await session.delete(source)


async def check_destination(session: AsyncSession, settings: Settings, source_id: str) -> None:
    await sync_sources(session, settings)
    source = await session.get(Source, source_id, with_for_update={"read": True})
    if source is None or (
        has_connector(source) and not any(s.id == source_id for s in settings.sources)
    ):
        raise Invalid("Выберите доступный источник")


async def move_vacancy(
    session: AsyncSession, settings: Settings, vacancy_id: int, source_id: str
) -> Vacancy:
    await check_destination(session, settings, source_id)
    vacancy = await session.get(Vacancy, vacancy_id, with_for_update=True)
    if vacancy is None:
        raise NotFound("Вакансия не найдена")
    if vacancy.creation_method != "manual":
        raise Invalid("Перенести можно только заполненную вручную вакансию")
    if vacancy.source_id != source_id:
        if await session.scalar(
            select(Vacancy.id).where(
                Vacancy.source_id == source_id, Vacancy.external_id == vacancy.external_id
            )
        ):
            raise Conflict("В источнике уже есть вакансия с таким идентификатором")
        vacancy.source_id = source_id
        await session.flush()
    return vacancy

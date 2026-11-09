"""settings.yaml from the UI, exclusion list, hh regions (spec §5.4, §8.5, §9)."""

import time
from typing import Annotated, Any

import httpx
from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import ColumnElement, func, select

from vacancy_aggregator.api.deps import SessionDep, StoreDep
from vacancy_aggregator.api.schemas import (
    CountResult,
    ExclusionOut,
    ExclusionPage,
    IdsRequest,
    SettingsDocument,
    SettingsOut,
    SettingsRaw,
)
from vacancy_aggregator.config import ConfigError
from vacancy_aggregator.config.store import ConfigStore, StaleConfigError, to_plain
from vacancy_aggregator.db.models import Exclusion
from vacancy_aggregator.domain.deletion import remove_exclusions
from vacancy_aggregator.domain.sources import sync_sources
from vacancy_aggregator.domain.stats import record_history, rewrite_deadline_history

router = APIRouter(tags=["settings"])


def _out(store: ConfigStore) -> SettingsOut:
    loaded = store.load()
    return SettingsOut(
        document=to_plain(loaded.document),
        effective=loaded.settings.model_dump(mode="json"),
        raw=store.raw(),
        path=str(store.path),
        version=store.version(),
        warnings=loaded.warnings,
    )


def _config_error(exc: ConfigError) -> HTTPException:
    return HTTPException(422, {"message": "settings.yaml не сохранён", "errors": exc.errors})


def _stale() -> HTTPException:
    return HTTPException(
        409,
        {
            "message": "settings.yaml изменился после открытия страницы",
            "errors": ["Загрузите актуальную версию и повторите правки."],
            "stale": True,
        },
    )


@router.get("/settings", response_model=SettingsOut)
async def get_settings(store: StoreDep) -> SettingsOut:
    try:
        return _out(store)
    except ConfigError as exc:
        raise _config_error(exc) from exc


@router.put("/settings", response_model=SettingsOut)
async def put_settings(store: StoreDep, session: SessionDep, body: SettingsDocument) -> SettingsOut:
    try:
        store.check_version(body.version)
        loaded = store.save_document(body.document)
    except StaleConfigError as exc:
        raise _stale() from exc
    except ConfigError as exc:
        raise _config_error(exc) from exc
    await sync_sources(session, loaded.settings)
    if body.recalculate_deadline:
        await rewrite_deadline_history(session, loaded.settings)
    await record_history(session, loaded.settings)  # spec 014 §2.1
    return _out(store)


@router.put("/settings/raw", response_model=SettingsOut)
async def put_settings_raw(store: StoreDep, session: SessionDep, body: SettingsRaw) -> SettingsOut:
    try:
        store.check_version(body.version)
        loaded = store.save_raw(body.text)
    except StaleConfigError as exc:
        raise _stale() from exc
    except ConfigError as exc:
        raise _config_error(exc) from exc
    await sync_sources(session, loaded.settings)
    await record_history(session, loaded.settings)  # spec 014 §2.1
    return _out(store)


@router.get("/exclusions", response_model=ExclusionPage)
async def list_exclusions(
    session: SessionDep,
    q: str | None = None,
    source_id: str | None = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> ExclusionPage:
    conditions: list[ColumnElement[bool]] = []
    if q:
        conditions.append(Exclusion.title.ilike(f"%{q}%") | Exclusion.company.ilike(f"%{q}%"))
    if source_id:
        conditions.append(Exclusion.source_id == source_id)
    total = await session.scalar(select(func.count(Exclusion.id)).where(*conditions)) or 0
    rows = await session.scalars(
        select(Exclusion)
        .where(*conditions)
        .order_by(Exclusion.deleted_at.desc(), Exclusion.id.desc())
        .offset(offset)
        .limit(limit)
    )
    return ExclusionPage(items=[ExclusionOut.model_validate(r) for r in rows], total=total)


@router.delete("/exclusions/{exclusion_id}", status_code=204)
async def delete_exclusion(session: SessionDep, exclusion_id: int) -> None:
    if not await remove_exclusions(session, [exclusion_id]):
        raise HTTPException(404, "exclusion not found")


@router.post("/exclusions/delete", response_model=CountResult)
async def delete_exclusions(session: SessionDep, body: IdsRequest) -> CountResult:
    return CountResult(count=await remove_exclusions(session, body.ids))


_AREAS: tuple[float, list[dict[str, Any]]] | None = None
_AREAS_TTL_S = 24 * 3600


def _trim(area: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": area["id"],
        "name": area["name"],
        "areas": [_trim(a) for a in area.get("areas") or []],
    }


@router.get("/hh/areas")
async def hh_areas() -> list[dict[str, Any]]:
    """hh.ru region tree for the settings UI (the public /areas endpoint is still open)."""
    global _AREAS
    if _AREAS is None or time.monotonic() - _AREAS[0] > _AREAS_TTL_S:
        try:
            async with httpx.AsyncClient(timeout=20) as client:
                response = await client.get(
                    "https://api.hh.ru/areas", headers={"HH-User-Agent": "vacancy-aggregator/0.1"}
                )
                response.raise_for_status()
        except httpx.HTTPError as exc:
            raise HTTPException(502, f"api.hh.ru/areas недоступен: {exc}") from exc
        _AREAS = (time.monotonic(), [_trim(a) for a in response.json()])
    return _AREAS[1]

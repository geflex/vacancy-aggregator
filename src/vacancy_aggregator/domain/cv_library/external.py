"""External CVs attached to platforms"""

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.db.models import ExternalCv
from vacancy_aggregator.domain.cv import CvError
from vacancy_aggregator.utils import UNSET, Unset


async def list_external_cvs(
    session: AsyncSession,
    *,
    snapshot_id: int | Unset | None = UNSET,
    variant_id: int | Unset | None = UNSET,
    platform: str | Unset = UNSET,
) -> list[ExternalCv]:
    expr = select(ExternalCv)
    if snapshot_id is not UNSET:
        expr = expr.where(ExternalCv.snapshot_id == snapshot_id)
    if variant_id is not UNSET:
        expr = expr.where(ExternalCv.variant_id == variant_id)
    if platform is not UNSET:
        expr = expr.where(ExternalCv.platform == platform)
    return list(await session.scalars(expr.order_by(ExternalCv.platform, ExternalCv.name)))


async def _get_external_cv(session: AsyncSession, cv_id: int) -> ExternalCv:
    cv = await session.get(ExternalCv, cv_id)
    if cv is None:
        raise CvError(404, "внешнее резюме не найдено")
    return cv


async def create_external_cv(
    session: AsyncSession,
    *,
    name: str,
    link: str,
    platform: str,
    variant_id: int | None,
    snapshot_id: int | None,
) -> ExternalCv:
    name = name.strip()
    if not name:
        raise CvError(422, "название внешнего резюме обязательно")
    cv = ExternalCv(
        name=name, link=link, platform=platform, variant_id=variant_id, snapshot_id=snapshot_id
    )
    session.add(cv)
    await session.flush()
    await session.refresh(cv)
    return cv


async def update_external_cv(
    session: AsyncSession,
    cv_id: int,
    name: str | Unset = UNSET,
    link: str | Unset = UNSET,
    variant_id: int | Unset | None = UNSET,
    snapshot_id: int | Unset | None = UNSET,
) -> ExternalCv:
    cv = await _get_external_cv(session, cv_id)
    if name is not UNSET:
        cv.name = name
    if link is not UNSET:
        cv.link = link
    if variant_id is not UNSET:
        cv.variant_id = variant_id
    if snapshot_id is not UNSET:
        cv.snapshot_id = snapshot_id
    cv.updated_at = func.now()
    await session.flush()
    await session.refresh(cv)
    return cv


async def delete_external_cv(session: AsyncSession, cv_id: int) -> None:
    cv = await _get_external_cv(session, cv_id)
    await session.delete(cv)
    await session.flush()

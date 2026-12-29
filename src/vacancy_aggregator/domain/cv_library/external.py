"""External CVs attached to platforms"""

from collections.abc import Callable

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.db.models import CvSnapshot, CvVariant, ExternalCv, Source
from vacancy_aggregator.domain.cv import CvError
from vacancy_aggregator.domain.sources import CUSTOM_PREFIX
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


def group_external_cvs(
    cvs: list[ExternalCv], key: Callable[[ExternalCv], int | None]
) -> dict[int, list[ExternalCv]]:
    groups: dict[int, list[ExternalCv]] = {}
    for cv in cvs:
        if (target := key(cv)) is not None:
            groups.setdefault(target, []).append(cv)
    return groups


async def _check_links(
    session: AsyncSession, variant_id: int | Unset | None, snapshot_id: int | Unset | None
) -> None:
    # Keep the targets alive until commit, even if another tab deletes one.
    for model, target, label in (
        (CvVariant, variant_id, "вариант"),
        (CvSnapshot, snapshot_id, "снимок"),
    ):
        if isinstance(target, int):
            query = (
                select(model.id)
                .where(model.id == target)
                .with_for_update(read=True, key_share=True)
            )
            if await session.scalar(query) is None:
                raise CvError(422, f"{label} резюме не найден")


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
    if platform.startswith(CUSTOM_PREFIX) and not await session.scalar(
        select(Source.id).where(Source.platform == platform).with_for_update(read=True)
    ):
        raise CvError(422, "Площадка больше не существует")
    await _check_links(session, variant_id, snapshot_id)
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
    await _check_links(session, variant_id, snapshot_id)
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

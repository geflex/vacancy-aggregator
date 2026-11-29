"""Resume tailoring to a vacancy (spec 037 §7): generate, history, detail, apply."""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Response

from vacancy_aggregator.api.deps import LlmStoreDep, SecretStoreDep, SessionDep, SkillStoreDep
from vacancy_aggregator.api.routes.cv._common import _detail, _variant
from vacancy_aggregator.api.routes.cv.variants import _preview
from vacancy_aggregator.api.schemas import (
    CvAdaptationApplied,
    CvAdaptationApplyIn,
    CvAdaptationDetail,
    CvAdaptationGenerate,
    CvAdaptationOut,
    CvSuggestionOut,
)
from vacancy_aggregator.db.models import CvAdaptation
from vacancy_aggregator.domain import cv as cv_domain
from vacancy_aggregator.domain import llm_context
from vacancy_aggregator.tailor import service as tailor
from vacancy_aggregator.tailor import store as tailor_store
from vacancy_aggregator.tailor.service import TailorError, TailorUnavailable

router = APIRouter(prefix="/cv", tags=["cv"])


def _suggestions(row: CvAdaptation) -> list[CvSuggestionOut]:
    return [CvSuggestionOut.model_validate(item) for item in row.suggestions or []]


def _out(row: CvAdaptation) -> CvAdaptationOut:
    return CvAdaptationOut(
        id=row.id,
        created_at=row.created_at,
        variant_id=row.variant_id,
        vacancy_id=row.vacancy_id,
        lang=row.lang,
        command_id=row.command_id,
        preset_id=row.preset_id,
        provider_id=row.provider_id,
        protocol=row.protocol,
        model=row.model,
        params=row.params or {},
        base_hash=row.base_hash,
        status=row.status,
        error=row.error,
        suggestions=_suggestions(row),
        input_tokens=row.input_tokens,
        output_tokens=row.output_tokens,
        duration_ms=row.duration_ms,
        decided_at=row.decided_at,
    )


def _row_detail(row: CvAdaptation) -> CvAdaptationDetail:
    return CvAdaptationDetail(
        **_out(row).model_dump(),
        system_prompt=row.system_prompt,
        user_prompt=row.user_prompt,
        warnings=row.warnings or [],
    )


def _unavailable(exc: Exception) -> HTTPException:
    return HTTPException(409, str(exc))


@router.post("/variants/{variant_id}/adaptations", response_model=CvAdaptationDetail)
async def generate_adaptation(
    session: SessionDep,
    llm_store: LlmStoreDep,
    secrets: SecretStoreDep,
    store: SkillStoreDep,
    variant_id: int,
    body: CvAdaptationGenerate | None = None,
) -> CvAdaptationDetail:
    """Generate suggestions; an error of the model is a row with `error`, not an HTTP error."""
    variant = await _variant(session, variant_id)
    try:
        prepared = tailor.prepare(llm_store.load(), secrets, body.command_id if body else None)
    except TailorUnavailable as exc:
        raise _unavailable(exc) from exc
    writer = tailor.writer_for(prepared)
    stored = await llm_context.get(session)
    try:
        row = await tailor.generate(
            session,
            variant,
            store.load(),
            prepared,
            writer,
            memory=stored.effective_memory(),
            profile_extra=stored.effective_profile_extra("tailor"),
        )
    except TailorError as exc:
        raise HTTPException(exc.status, str(exc)) from exc
    return _row_detail(row)


@router.get("/variants/{variant_id}/adaptations", response_model=list[CvAdaptationOut])
async def list_adaptations(
    session: SessionDep,
    variant_id: int,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> list[CvAdaptationOut]:
    await _variant(session, variant_id)
    return [_out(row) for row in await tailor.list_(session, variant_id, limit)]


@router.get("/adaptations/{adaptation_id}", response_model=CvAdaptationDetail)
async def get_adaptation(session: SessionDep, adaptation_id: int) -> CvAdaptationDetail:
    try:
        row = await tailor.get(session, adaptation_id)
    except tailor_store.AdaptationNotFound as exc:
        raise HTTPException(404, "адаптация не найдена") from exc
    return _row_detail(row)


def _accepted(value: str | None) -> list[str]:
    """`accepted=s1,s2` — the suggestions whose result is shown (spec 037 §5.1)."""
    return [item for item in (value or "").split(",") if item]


@router.get("/adaptations/{adaptation_id}/compare", response_model=cv_domain.CvCompare)
async def compare_adaptation(
    session: SessionDep,
    store: SkillStoreDep,
    adaptation_id: int,
    accepted: Annotated[str | None, Query()] = None,
) -> cv_domain.CvCompare:
    """The variant and the result of the accepted suggestions: the compare screen's payload."""
    try:
        return await tailor.compare(session, adaptation_id, _accepted(accepted), store.load())
    except tailor_store.AdaptationNotFound as exc:
        raise HTTPException(404, "адаптация не найдена") from exc
    except TailorError as exc:
        raise HTTPException(exc.status, str(exc)) from exc


@router.get("/adaptations/{adaptation_id}/preview")
async def preview_adaptation(
    session: SessionDep,
    store: SkillStoreDep,
    adaptation_id: int,
    accepted: Annotated[str | None, Query()] = None,
) -> Response:
    """HTML or PDF of the accepted suggestions, like the variant's own preview (spec 037 §5.1)."""
    try:
        built = await tailor.preview(session, adaptation_id, _accepted(accepted), store.load())
    except tailor_store.AdaptationNotFound as exc:
        raise HTTPException(404, "адаптация не найдена") from exc
    except TailorError as exc:
        raise HTTPException(exc.status, str(exc)) from exc
    return _preview(built)


@router.post("/adaptations/{adaptation_id}/apply", response_model=CvAdaptationApplied)
async def apply_adaptation(
    session: SessionDep, store: SkillStoreDep, adaptation_id: int, body: CvAdaptationApplyIn
) -> CvAdaptationApplied:
    try:
        variant, row = await tailor.apply(
            session, adaptation_id, body.accepted, body.base_hash, store.load()
        )
    except tailor_store.AdaptationNotFound as exc:
        raise HTTPException(404, "адаптация не найдена") from exc
    except TailorError as exc:
        raise HTTPException(exc.status, str(exc)) from exc
    return CvAdaptationApplied(
        variant=await _detail(session, variant, store.load()),
        adaptation=_row_detail(row),
    )

"""Hand filling a vacancy's metadata by LLM (spec 047 §7)."""

from fastapi import APIRouter, HTTPException

from vacancy_aggregator.api.deps import (
    LlmStoreDep,
    PlaceStoreDep,
    SecretStoreDep,
    SessionDep,
    SkillStoreDep,
    SpecializationStoreDep,
)
from vacancy_aggregator.api.schemas import (
    FillAppliedOut,
    FillApply,
    FillFieldOut,
    FillIn,
    FillOut,
    FillResetOut,
)
from vacancy_aggregator.db.models import Vacancy
from vacancy_aggregator.domain import metadata_fill
from vacancy_aggregator.domain.errors import Invalid
from vacancy_aggregator.domain.vacancies import find as find_vacancy
from vacancy_aggregator.metadata import service

router = APIRouter(tags=["vacancies"])


async def _vacancy(session: SessionDep, vacancy_id: int) -> Vacancy:
    vacancy = await find_vacancy(session, vacancy_id)
    if vacancy is None:
        raise HTTPException(404, "vacancy not found")
    return vacancy


@router.post("/vacancies/{vacancy_id}/metadata/fill", response_model=FillOut)
async def fill_metadata(
    session: SessionDep,
    llm_store: LlmStoreDep,
    secrets: SecretStoreDep,
    skills: SkillStoreDep,
    specializations: SpecializationStoreDep,
    places: PlaceStoreDep,
    vacancy_id: int,
    body: FillIn | None = None,
) -> FillOut:
    """The model's suggestions for the vacancy: nothing is written (spec §3.2)."""
    vacancy = await _vacancy(session, vacancy_id)
    try:
        prepared = service.prepare(llm_store.load(), secrets, body.command_id if body else None)
    except service.FillUnavailable as exc:
        raise HTTPException(409, str(exc)) from exc
    except service.FillError as exc:
        raise HTTPException(exc.status, str(exc)) from exc
    try:
        result = await service.fill(
            vacancy,
            prepared,
            service.writer_for(prepared),
            skills=skills.load(),
            specializations=specializations.load(),
            places=places.load(),
        )
    except service.FillError as exc:
        raise HTTPException(exc.status, str(exc)) from exc
    return FillOut(
        fields=[FillFieldOut(**vars(f)) for f in result.fields],
        command_id=result.command_id,
        provider_id=result.provider_id,
        model=result.model,
        input_tokens=result.input_tokens,
        output_tokens=result.output_tokens,
        duration_ms=result.duration_ms,
        warnings=result.warnings,
    )


@router.post("/vacancies/{vacancy_id}/metadata/fill/apply", response_model=FillAppliedOut)
async def apply_metadata_fill(
    session: SessionDep,
    skills: SkillStoreDep,
    specializations: SpecializationStoreDep,
    places: PlaceStoreDep,
    vacancy_id: int,
    body: FillApply,
) -> FillAppliedOut:
    """Write the confirmed fields; the user's own edits are skipped (spec §3.3)."""
    vacancy = await _vacancy(session, vacancy_id)
    try:
        result = await metadata_fill.apply(
            session,
            vacancy,
            body.values,
            registry=skills.load(),
            specializations=specializations.load(),
            places=places.load(),
        )
    except Invalid as exc:
        raise HTTPException(422, str(exc)) from exc
    return FillAppliedOut(**vars(result))


@router.delete("/vacancies/{vacancy_id}/metadata/fill/{field}", response_model=FillResetOut)
async def reset_metadata_fill(
    session: SessionDep, places: PlaceStoreDep, vacancy_id: int, field: str
) -> FillResetOut:
    """«Вернуть исходное»: the value the fill replaced, or the field empty (spec §3.4)."""
    vacancy = await _vacancy(session, vacancy_id)
    try:
        result = await metadata_fill.reset(session, vacancy, field, places=places.load())
    except Invalid as exc:
        raise HTTPException(422, str(exc)) from exc
    return FillResetOut(field=field, **vars(result))

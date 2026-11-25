"""The cover letter draft of a vacancy (spec 046 §5)."""

from fastapi import APIRouter, HTTPException

from vacancy_aggregator.api.deps import Session, SessionDep
from vacancy_aggregator.api.schemas import DraftOut, DraftWrite
from vacancy_aggregator.domain import cover_letter_draft as drafts
from vacancy_aggregator.domain import vacancies

router = APIRouter(tags=["applications"])


async def _vacancy(session: Session, vacancy_id: int) -> None:
    if await vacancies.find(session, vacancy_id) is None:
        raise HTTPException(404, "вакансия не найдена")


def _out(row: object) -> DraftOut:
    return DraftOut.model_validate(row, from_attributes=True)


@router.get("/vacancies/{vacancy_id}/cover-letter-draft", response_model=DraftOut | None)
async def get_draft(session: SessionDep, vacancy_id: int) -> DraftOut | None:
    await _vacancy(session, vacancy_id)
    row = await drafts.get(session, vacancy_id)
    return _out(row) if row is not None else None


@router.put("/vacancies/{vacancy_id}/cover-letter-draft", response_model=DraftOut | None)
async def put_draft(session: SessionDep, vacancy_id: int, body: DraftWrite) -> DraftOut | None:
    await _vacancy(session, vacancy_id)
    current = await drafts.get(session, vacancy_id)
    lang = body.lang or (current.lang if current is not None else "ru")
    cv_variant_id = (
        body.cv_variant_id
        if "cv_variant_id" in body.model_fields_set
        else (current.cv_variant_id if current is not None else None)
    )
    generation_id = (
        body.generation_id
        if "generation_id" in body.model_fields_set
        else (current.generation_id if current is not None else None)
    )
    try:
        row = await drafts.upsert(
            session,
            vacancy_id,
            text=body.text,
            lang=lang,
            cv_variant_id=cv_variant_id,
            source=body.source,
            generation_id=generation_id,
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return _out(row) if row is not None else None


@router.delete("/vacancies/{vacancy_id}/cover-letter-draft", status_code=204)
async def delete_draft(session: SessionDep, vacancy_id: int) -> None:
    await _vacancy(session, vacancy_id)
    await drafts.delete(session, vacancy_id)

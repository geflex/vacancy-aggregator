"""The user's memory and extra profile facts (spec 053 §6): read and save one document."""

from fastapi import APIRouter, HTTPException

from vacancy_aggregator.api.deps import SessionDep
from vacancy_aggregator.api.schemas import LlmContextOut, LlmContextWrite
from vacancy_aggregator.domain import llm_context

router = APIRouter(tags=["llm"])


def _out(context: llm_context.LlmContext) -> LlmContextOut:
    return LlmContextOut(**llm_context.as_dict(context), limits=llm_context.limits())


@router.get("/llm-context", response_model=LlmContextOut)
async def get_context(session: SessionDep) -> LlmContextOut:
    return _out(await llm_context.get(session))


@router.put("/llm-context", response_model=LlmContextOut)
async def save_context(session: SessionDep, body: LlmContextWrite) -> LlmContextOut:
    try:
        context = await llm_context.update(
            session,
            memory=body.memory,
            memory_enabled=body.memory_enabled,
            profile_extra=body.profile_extra,
            usage=body.usage.model_dump(),
            version=body.version,
        )
    except llm_context.LlmContextStale as exc:
        raise HTTPException(
            409,
            {"message": "память изменилась после открытия", "stale": True, "code": "stale"},
        ) from exc
    except llm_context.LlmContextInvalid as exc:
        raise HTTPException(422, str(exc)) from exc
    return _out(context)

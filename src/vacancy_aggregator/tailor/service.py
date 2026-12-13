"""Tailoring a resume variant to its vacancy by one structured LLM call (spec 037 §4.4, §5.2).

The service keeps the database and the model: the material is pure (`tailor.material`), the rows
are in `tailor.store`. A generation is attempted up to three times; its input is stored before the
call, so even an error shows what was asked.
"""

import time
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any, cast

from langchain_core.messages import HumanMessage, SystemMessage
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.analyst.models import create_chat_model, create_structured_writer
from vacancy_aggregator.companies import registry as company_registry
from vacancy_aggregator.cv.model import Lang, merge
from vacancy_aggregator.cv.resolve import resolve
from vacancy_aggregator.cv.skills import vacancy_skills
from vacancy_aggregator.db.models import CvAdaptation, CvVariant, Vacancy
from vacancy_aggregator.domain import cv as cv_domain
from vacancy_aggregator.llm.config import (
    TAILOR_STEPS,
    ChatCommand,
    LlmConfig,
    LLMRequest,
    Provider,
)
from vacancy_aggregator.llm.secrets import SecretStore
from vacancy_aggregator.prompts import PromptMissing, get_library
from vacancy_aggregator.skills.registry import Registry
from vacancy_aggregator.tailor import material, store
from vacancy_aggregator.tailor.schema import Suggestion, TailorReply

ATTEMPTS = 3


class TailorUnavailable(Exception):
    """The function cannot run: what to set up, for the UI (no history row is made)."""


class TailorError(Exception):
    """A request the variant or the adaptation does not allow."""

    def __init__(self, status: int, message: str) -> None:
        self.status = status
        super().__init__(message)


@dataclass(frozen=True)
class Prepared:
    command: ChatCommand
    provider: Provider
    api_key: str
    steps: dict[str, LLMRequest]
    prompts: dict[str, str]


def prepare(config: LlmConfig, secrets: SecretStore, command_id: str | None) -> Prepared:
    command = config.command(command_id) if command_id else config.default_command("tailor")
    if command is None:
        raise TailorUnavailable(
            f"Нет команды адаптации {command_id!r}: добавьте её в «Настройки → LLM»."
            if command_id
            else "Нет команды адаптации: добавьте её в «Настройки → LLM»."
        )
    if command.kind != "tailor":
        raise TailorUnavailable(f"Команда {command.id!r} не для адаптации.")
    if not command.enabled:
        raise TailorUnavailable(f"Команда {command.id!r} выключена.")
    provider = config.provider(command.provider)
    if provider is None:
        raise TailorUnavailable(f"Нет провайдера {command.provider!r}.")
    found = secrets.resolve(provider)
    if found is None:
        raise TailorUnavailable(f"Не задан ключ API провайдера {provider.title}.")
    library = get_library()
    try:
        prompts = {
            step: library.text(
                config.step(command, step).prompt,
                f"builtin.tailor.{step}",
            )
            for step in TAILOR_STEPS
        }
    except PromptMissing as exc:
        raise TailorUnavailable(str(exc)) from exc
    steps = {step: config.effective(command, step=step) for step in TAILOR_STEPS}
    return Prepared(
        command=command,
        provider=provider,
        api_key=found[0],
        steps=steps,
        prompts=prompts,
    )


def writer_for(prepared: Prepared) -> Any:
    """The step's writer: a tool call whose payload is `TailorReply` (as `analyst.models`)."""
    suggest = prepared.steps["suggest"]
    model = create_chat_model(prepared.provider, prepared.api_key, suggest.model, suggest.params)
    return create_structured_writer(model, TailorReply)


def _usage(raw: Any) -> tuple[int, int]:
    usage = getattr(raw, "usage_metadata", None) or {}
    if not isinstance(usage, dict):
        return 0, 0
    return int(usage.get("input_tokens") or 0), int(usage.get("output_tokens") or 0)


async def _vacancy_material(
    session: AsyncSession,
    vacancy: Vacancy,
    profile: Any,
    merged: dict[str, Any],
    resolution: Any,
    registry: Registry,
    company: str | None,
) -> dict[str, Any]:
    skills = await cv_domain.position_skills(session, vacancy)
    entries = []
    if isinstance(skills, list):
        names = [k.get("name") if isinstance(k, dict) else k for k in skills]
        entries = vacancy_skills(
            [str(n) for n in names if n],
            profile=profile,
            overrides=merged,
            resolution=resolution,
            registry=registry,
        )
    return material.vacancy_material(
        vacancy.effective_title,
        company,
        vacancy.effective_description or "",
        entries,
    )


async def _company_name(session: AsyncSession, vacancy: Vacancy) -> str | None:
    """The vacancy's company by its canonical name (spec 021 §4.1)."""
    raw = (vacancy.effective_metadata or {}).get("company")
    if not isinstance(raw, str) or not raw.strip():
        return None
    ref = (await company_registry.refs_of(session, [raw])).get(raw)
    return ref.name if ref is not None else raw


async def generate(
    session: AsyncSession,
    variant: CvVariant,
    registry: Registry,
    prepared: Prepared,
    writer: Any,
    *,
    wishes: str | None = None,
    memory: str | None = None,
    profile_extra: str | None = None,
) -> CvAdaptation:
    """Generate the suggestions for a variant: `running` → `pending` or `error` (spec §4.4)."""
    vacancy = await cv_domain.find_vacancy(session, variant.vacancy_id)
    if variant.vacancy_id is None or vacancy is None:
        raise TailorError(409, "Сначала привяжите к варианту вакансию.")
    bases = await cv_domain.Bases(session).load()
    base = await bases.of(variant)
    resolution = resolve(base.profile, base.merged, registry, date.today())
    if resolution.errors:
        raise TailorError(422, "В варианте резюме есть ошибки: исправьте их в редакторе.")
    lang = resolution.cv.lang
    today = date.today()
    company = await _company_name(session, vacancy)
    ctx = material.Context(
        profile=base.profile,
        overrides=base.merged,
        own=variant.overrides or {},
        inherited=base.inherited,
        resolution=resolution,
        registry=registry,
        lang=lang,
        today=today,
    )
    prompts = prepared.prompts
    resume = material.resume_material(ctx)
    vacancy_data = await _vacancy_material(
        session, vacancy, base.profile, base.merged, resolution, registry, company
    )
    system = prompts["suggest"]
    user = material.user_prompt(resume, vacancy_data, lang, wishes, memory, profile_extra)
    record: dict[str, Any] = {
        "variant_id": variant.id,
        "vacancy_id": vacancy.id,
        "lang": lang,
        "command_id": prepared.command.id,
        "provider_id": prepared.provider.id,
        "protocol": prepared.provider.protocol,
        "model": prepared.steps["suggest"].model,
        "params": prepared.steps["suggest"].params,
        "system_prompt": system,
        "user_prompt": user,
        "base_hash": material.base_hash(base.profile, base.merged),
    }
    row = await store.start(session, **record)
    messages = [SystemMessage(content=system), HumanMessage(content=user)]
    started = time.monotonic()
    input_tokens = output_tokens = 0
    suggestions: list[Suggestion] = []
    warnings: list[material.ValidatorWarning] = []
    status, error = "error", None
    for _ in range(ATTEMPTS):
        try:
            reply = await writer.ainvoke(messages)
        except Exception as exc:  # a provider error: keep it for the page
            error = str(exc) or exc.__class__.__name__
            break
        got_in, got_out = _usage(reply.get("raw"))
        input_tokens += got_in
        output_tokens += got_out
        if reply.get("parsed") is None:
            error = f"ответ не по схеме: {reply.get('parsing_error') or 'нет вызова'}"
            continue
        try:
            suggestions, warnings = material.validate(reply["parsed"], ctx)
        except Exception as exc:  # the checker is the second line of defence
            error = f"не удалось проверить ответ: {exc}"
            break
        status, error = "pending", None
        break
    await store.finish(
        session,
        row.id,
        status=status,
        error=error,
        suggestions=[s.model_dump() for s in suggestions],
        warnings=warnings,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        duration_ms=round((time.monotonic() - started) * 1000),
    )
    await store.supersede(session, variant.id, exclude=row.id)
    return await store.get(session, row.id)


async def _decided(
    session: AsyncSession,
    row: CvAdaptation,
    accepted: list[str],
    registry: Registry,
) -> tuple[CvVariant, cv_domain.Base, list[Suggestion], dict[str, Any]]:
    """The variant, its base, all suggestions and the own overrides after the accepted ones.

    Apply, the comparison and the preview share it, so all three read the same decisions
    (spec 037 §5.2). The base is rebuilt: a change of the resume after the generation is a 409."""
    try:
        variant = await cv_domain.get_variant(session, row.variant_id)
    except cv_domain.CvError as exc:
        raise TailorError(409, "Вариант удалён.") from exc
    bases = await cv_domain.Bases(session).load()
    base = await bases.of(variant)
    if material.base_hash(base.profile, base.merged) != row.base_hash:
        raise TailorError(409, "Резюме изменилось после генерации: сгенерируйте заново.")
    suggestions = [Suggestion.model_validate(item) for item in row.suggestions or []]
    known = {s.id for s in suggestions if s.status == "pending"}
    unknown = sorted(set(accepted) - known)
    if unknown:
        raise TailorError(409, f"Неизвестные предложения: {', '.join(unknown)}.")
    accepted_set = set(accepted)
    chosen = [s for s in suggestions if s.id in accepted_set]
    lang = cast(Lang, row.lang)
    resolution = resolve(base.profile, base.merged, registry, date.today(), lang=lang)
    ctx = material.Context(
        profile=base.profile,
        overrides=base.merged,
        own=variant.overrides or {},
        inherited=base.inherited,
        resolution=resolution,
        registry=registry,
        lang=lang,
        today=date.today(),
        adaptation_id=row.id,
    )
    return variant, base, suggestions, material.apply_values(ctx, chosen)


async def apply(
    session: AsyncSession,
    adaptation_id: int,
    accepted: list[str],
    base_hash: str | None,
    registry: Registry,
) -> tuple[CvVariant, CvAdaptation]:
    """Write the accepted suggestions into the variant's own overrides (spec §5.2).

    The base is rebuilt and compared with the stored hash: a change of the resume after the
    generation is a 409, not a partly outdated result."""
    row = await store.get(session, adaptation_id)
    if row.status != "pending":
        raise TailorError(409, "Адаптация уже закрыта: сгенерируйте новую.")
    if base_hash and base_hash != row.base_hash:
        raise TailorError(409, "Резюме изменилось после генерации: сгенерируйте заново.")
    variant, _, suggestions, overrides = await _decided(session, row, accepted, registry)
    variant = await cv_domain.update_variant(session, variant.id, overrides=overrides)
    accepted_set = set(accepted)
    for suggestion in suggestions:
        suggestion.status = "applied" if suggestion.id in accepted_set else "rejected"
    row.suggestions = [s.model_dump() for s in suggestions]
    row.status = "applied" if accepted_set else "rejected"
    row.error = None
    row.decided_at = datetime.now(UTC)
    await session.flush()
    return variant, row


async def compare(
    session: AsyncSession, adaptation_id: int, accepted: list[str], registry: Registry
) -> cv_domain.CvCompare:
    """The variant and the result of the accepted suggestions, without saving it (spec §5.1)."""
    row = await store.get(session, adaptation_id)
    if row.status != "pending":
        raise TailorError(409, "Адаптация уже закрыта: сравнение доступно только до решения.")
    variant, _, _, overrides = await _decided(session, row, accepted, registry)
    return await cv_domain.compare_with_overrides(
        session, variant, overrides, registry, "После правок", lang=cast(Lang, row.lang)
    )


async def preview(
    session: AsyncSession, adaptation_id: int, accepted: list[str], registry: Registry
) -> cv_domain.Built:
    """The resume of the accepted suggestions as HTML/PDF, without saving it (spec §5.1)."""
    row = await store.get(session, adaptation_id)
    if row.status != "pending":
        raise TailorError(409, "Адаптация уже закрыта: предпросмотр доступен только до решения.")
    _, base, _, overrides = await _decided(session, row, accepted, registry)
    return await cv_domain.build_from_base(
        session,
        base.profile,
        merge(base.inherited, overrides),
        registry,
        pdf=True,
        strict=False,
        lang=cast(Lang, row.lang),
    )


async def list_(session: AsyncSession, variant_id: int, limit: int) -> list[CvAdaptation]:
    return await store.list_(session, variant_id, limit)


async def get(session: AsyncSession, adaptation_id: int) -> CvAdaptation:
    return await store.get(session, adaptation_id)

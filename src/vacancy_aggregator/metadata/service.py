"""One structured LLM call that proposes values of a vacancy's metadata (spec 047 §3, §5).

Like `tailor.service`: the database and the model are kept apart; the material is pure
(`metadata.material`), nothing is written here. A call is attempted up to three times, and the
tokens of every attempt are summed (spec §3.6).
"""

import time
from dataclasses import dataclass
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from vacancy_aggregator.analyst.models import create_chat_model, create_structured_writer
from vacancy_aggregator.db.models import Vacancy
from vacancy_aggregator.llm.config import (
    METADATA_STEPS,
    ChatCommand,
    LlmConfig,
    LLMRequest,
    Provider,
)
from vacancy_aggregator.llm.secrets import SecretStore
from vacancy_aggregator.metadata import material
from vacancy_aggregator.metadata.schema import MetadataFillReply
from vacancy_aggregator.places import PlaceRegistry
from vacancy_aggregator.prompts import PromptMissing, get_library
from vacancy_aggregator.skills import Registry
from vacancy_aggregator.specializations import SpecializationRegistry

ATTEMPTS = 3


class FillUnavailable(Exception):
    """The function cannot run: what to set up, for the UI (409, spec §3.6)."""


class FillError(Exception):
    """The model gave no usable answer after the attempts (502)."""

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


@dataclass(frozen=True)
class Proposal:
    field: str
    before: Any
    before_origin: str | None
    after: Any
    reason: str


@dataclass(frozen=True)
class Result:
    fields: list[Proposal]
    command_id: str
    provider_id: str
    model: str
    input_tokens: int
    output_tokens: int
    duration_ms: int
    warnings: list[str]


def prepare(config: LlmConfig, secrets: SecretStore, command_id: str | None) -> Prepared:
    requested = command_id is not None
    command = config.command(command_id) if command_id else config.default_command("metadata")
    if command is None:
        if requested:
            raise FillError(422, f"Нет команды дозаполнения {command_id!r}.")
        raise FillUnavailable("Нет команды дозаполнения: добавьте её в «Настройки → LLM».")
    if command.kind != "metadata":
        raise FillUnavailable(f"Команда {command.id!r} не для дозаполнения.")
    if not command.enabled:
        raise FillUnavailable(f"Команда {command.id!r} выключена.")
    provider = config.provider(command.provider)
    if provider is None:
        raise FillUnavailable(f"Нет провайдера {command.provider!r}.")
    found = secrets.resolve(provider)
    if found is None:
        raise FillUnavailable(f"Не задан ключ API провайдера {provider.title}.")
    library = get_library()
    try:
        prompts = {
            step: library.text(
                config.step(command, step).prompt,
                f"builtin.metadata.{step}",
            )
            for step in METADATA_STEPS
        }
    except PromptMissing as exc:
        raise FillUnavailable(str(exc)) from exc
    steps = {step: config.effective(command, step=step) for step in METADATA_STEPS}
    return Prepared(
        command=command,
        provider=provider,
        api_key=found[0],
        steps=steps,
        prompts=prompts,
    )


def writer_for(prepared: Prepared) -> Any:
    """The step's writer: a tool call whose payload is `MetadataFillReply` (as `analyst.models`)."""
    fill = prepared.steps["fill"]
    model = create_chat_model(prepared.provider, prepared.api_key, fill.model, fill.params)
    return create_structured_writer(model, MetadataFillReply)


def _usage(raw: Any) -> tuple[int, int]:
    usage = getattr(raw, "usage_metadata", None) or {}
    if not isinstance(usage, dict):
        return 0, 0
    return int(usage.get("input_tokens") or 0), int(usage.get("output_tokens") or 0)


def current(vacancy: Vacancy) -> dict[str, Any]:
    """The stored source metadata without the fields the user edited by hand (spec §4.3)."""
    manual = vacancy.manual_metadata or {}
    return {k: v for k, v in (vacancy.source_metadata or {}).items() if k not in manual}


async def fill(
    vacancy: Vacancy,
    prepared: Prepared,
    writer: Any,
    *,
    skills: Registry,
    specializations: SpecializationRegistry,
    places: PlaceRegistry,
) -> Result:
    """Ask the model and normalize its reply; raise `FillError` when every attempt failed."""
    source = current(vacancy)
    origin = {
        k: v for k, v in (vacancy.metadata_origin or {}).items() if k not in vacancy.manual_metadata
    }
    words = material.build_input(
        title=vacancy.effective_title,
        source_metadata=source,
        origin=origin,
        description=vacancy.effective_description,
        places=places,
        specializations=specializations,
    )
    system = prepared.prompts["fill"]
    messages = [SystemMessage(content=system), HumanMessage(content=words.user)]
    started = time.monotonic()
    input_tokens = output_tokens = 0
    reply: MetadataFillReply | None = None
    error = "модель не ответила"
    for _ in range(ATTEMPTS):
        try:
            answer = await writer.ainvoke(messages)
        except Exception as exc:  # a provider error: try again, keep the last text
            error = str(exc) or exc.__class__.__name__
            continue
        got_in, got_out = _usage(answer.get("raw"))
        input_tokens += got_in
        output_tokens += got_out
        if answer.get("parsed") is None:
            error = f"ответ не по схеме: {answer.get('parsing_error') or 'нет вызова'}"
            continue
        reply = answer["parsed"]
        break
    if reply is None:
        raise FillError(502, error)

    normalized = material.normalize(
        reply, source, places=places, skills=skills, specializations=specializations
    )
    fields = [
        Proposal(
            field=name,
            before=source.get(name),
            before_origin=origin.get(name),
            after=value,
            reason=normalized.reasons.get(name, ""),
        )
        for name, value in normalized.values.items()
        if name not in vacancy.manual_metadata
    ]
    return Result(
        fields=fields,
        command_id=prepared.command.id,
        provider_id=prepared.provider.id,
        model=prepared.steps["fill"].model,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        duration_ms=round((time.monotonic() - started) * 1000),
        warnings=words.warnings + normalized.warnings,
    )

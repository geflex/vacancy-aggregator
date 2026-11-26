"""One structured LLM call that proposes values of a vacancy's metadata (spec 047 §3, §5).

Like `tailor.service`: the database and the model are kept apart; the material is pure
(`metadata.material`), nothing is written here. A call is attempted up to three times, and the
tokens of every attempt are summed (spec §3.6).
"""

import time
from dataclasses import dataclass
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from vacancy_aggregator.analyst.models import chat_model, structured
from vacancy_aggregator.db.models import Vacancy
from vacancy_aggregator.llm.config import METADATA_STEPS, LlmConfig, MetadataPreset, Provider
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
    preset: MetadataPreset
    provider: Provider
    api_key: str

    def prompts(self) -> dict[str, str]:
        """The system prompt of the step as sent: the preset's reference or the built-in one."""
        library = get_library()
        try:
            return {
                step: library.resolve_step(self.preset.prompts, f"metadata.{step}")
                for step in METADATA_STEPS
            }
        except PromptMissing as exc:
            raise FillUnavailable(str(exc)) from exc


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
    preset_id: str
    provider_id: str
    model: str
    input_tokens: int
    output_tokens: int
    duration_ms: int
    warnings: list[str]


def prepare(config: LlmConfig, secrets: SecretStore, preset_id: str | None) -> Prepared:
    requested = preset_id is not None
    preset_id = preset_id or config.default_metadata_preset
    preset = config.metadata_preset(preset_id) if preset_id else None
    if preset is None:
        if requested:
            raise FillError(422, f"Нет пресета дозаполнения {preset_id!r}.")
        raise FillUnavailable("Нет пресета дозаполнения: добавьте его в «Настройки → LLM».")
    provider = config.provider(preset.provider)
    if provider is None:
        raise FillUnavailable(f"Нет провайдера {preset.provider!r}.")
    found = secrets.resolve(provider)
    if found is None:
        raise FillUnavailable(f"Не задан ключ API провайдера {provider.title}.")
    return Prepared(preset=preset, provider=provider, api_key=found[0])


def writer_for(prepared: Prepared) -> Any:
    """The step's writer: a tool call whose payload is `MetadataFillReply` (as `analyst.models`)."""
    model = chat_model(prepared.provider, prepared.api_key, prepared.preset)
    return structured(model, MetadataFillReply)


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
    system = prepared.prompts()["fill"]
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
        preset_id=prepared.preset.id,
        provider_id=prepared.provider.id,
        model=prepared.preset.model,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        duration_ms=round((time.monotonic() - started) * 1000),
        warnings=words.warnings + normalized.warnings,
    )

"""The feed review's model calls (spec 052 §5.3, §7.2): two structured steps, three attempts."""

from dataclasses import dataclass
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from vacancy_aggregator.analyst.models import chat_model, structured
from vacancy_aggregator.chat.config import ChatCommand
from vacancy_aggregator.feed_review.schemas import FeedDecisionReply, FeedTriageReply
from vacancy_aggregator.llm.config import LlmConfig, Provider, StepPreset
from vacancy_aggregator.llm.secrets import SecretStore
from vacancy_aggregator.prompts import PromptMissing, get_library

ATTEMPTS = 3


class FeedReviewUnavailable(Exception):
    """The command cannot run: provider, model or key are not configured (409)."""


class FeedReviewError(Exception):
    """The model gave no usable answer after the attempts (502 at the item level)."""


@dataclass(frozen=True)
class Prepared:
    command: ChatCommand
    provider: Provider
    api_key: str
    preset: StepPreset
    prompts: dict[str, str]


@dataclass(frozen=True)
class StepResult[T]:
    reply: T
    input_tokens: int = 0
    output_tokens: int = 0
    cached_input_tokens: int | None = None


def prepare(command: ChatCommand, config: LlmConfig, secrets: SecretStore) -> Prepared:
    if command.kind != "feed_review":
        raise FeedReviewUnavailable("команда не является разбором ленты")
    if not command.provider or not command.model:
        raise FeedReviewUnavailable("У команды разбора нет провайдера или модели.")
    provider = config.provider(command.provider)
    if provider is None:
        raise FeedReviewUnavailable(
            f"Нет провайдера {command.provider!r}: проверьте «Настройки → LLM»."
        )
    found = secrets.resolve(provider)
    if found is None:
        raise FeedReviewUnavailable(
            f"Не задан ключ API провайдера {provider.title}: «Настройки → LLM»."
        )
    library = get_library()
    fallbacks = {
        "triage": "builtin.feed-review.triage",
        "decide": "builtin.feed-review.decide",
    }
    prompts: dict[str, str] = {}
    try:
        for step, fallback in fallbacks.items():
            prompts[step] = library.text(command.prompts.get(step), fallback)
    except PromptMissing as exc:
        raise FeedReviewUnavailable(str(exc)) from exc
    preset = StepPreset(
        id=command.id,
        name=command.name,
        provider=command.provider,
        model=command.model,
        params=command.params,
    )
    return Prepared(command, provider, found[0], preset, prompts)


def writer_for(prepared: Prepared, schema: type[Any]) -> Any:
    model = chat_model(prepared.provider, prepared.api_key, prepared.preset)
    return structured(model, schema)


def usage(raw: Any) -> tuple[int, int, int | None]:
    """Input, output and cached input tokens of one attempt; cache is None when unknown."""
    meta = getattr(raw, "usage_metadata", None) or {}
    if not isinstance(meta, dict):
        meta = {}
    input_tokens = int(meta.get("input_tokens") or 0)
    output_tokens = int(meta.get("output_tokens") or 0)
    details = meta.get("input_token_details") or {}
    cached = details.get("cache_read") if isinstance(details, dict) else None
    if cached is None:
        response = getattr(raw, "response_metadata", None) or {}
        usage_meta = response.get("usage") if isinstance(response, dict) else None
        if isinstance(usage_meta, dict):
            cached = usage_meta.get("cache_read_input_tokens")
    return input_tokens, output_tokens, int(cached) if cached is not None else None


def _messages(prepared: Prepared, step: str, user: str) -> list[Any]:
    return [
        SystemMessage(content=prepared.prompts[step]),
        HumanMessage(content=user),
    ]


async def _call(
    prepared: Prepared,
    step: str,
    user: str,
    schema: type[Any],
    writer: Any | None,
) -> StepResult[Any]:
    writer = writer or writer_for(prepared, schema)
    messages = _messages(prepared, step, user)
    input_tokens = output_tokens = 0
    cached: int | None = None
    error = "модель не ответила"
    for _ in range(ATTEMPTS):
        try:
            answer = await writer.ainvoke(messages)
        except Exception as exc:  # provider error: another attempt, keep the text
            error = str(exc) or exc.__class__.__name__
            continue
        got_in, got_out, got_cached = usage(answer.get("raw"))
        input_tokens += got_in
        output_tokens += got_out
        if got_cached is not None:
            cached = (cached or 0) + got_cached
        if answer.get("parsed") is None:
            error = f"ответ не по схеме: {answer.get('parsing_error') or 'нет вызова'}"
            continue
        return StepResult(answer["parsed"], input_tokens, output_tokens, cached)
    raise FeedReviewError(error)


async def triage(
    prepared: Prepared, user: str, writer: Any | None = None
) -> StepResult[FeedTriageReply]:
    result = await _call(prepared, "triage", user, FeedTriageReply, writer)
    return StepResult(
        result.reply, result.input_tokens, result.output_tokens, result.cached_input_tokens
    )


async def decide(
    prepared: Prepared, user: str, writer: Any | None = None
) -> StepResult[FeedDecisionReply]:
    result = await _call(prepared, "decide", user, FeedDecisionReply, writer)
    return StepResult(
        result.reply, result.input_tokens, result.output_tokens, result.cached_input_tokens
    )

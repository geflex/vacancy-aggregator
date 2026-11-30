"""The feed review's model calls (spec 052 §5.3, §7.2): two structured steps, three attempts."""

from dataclasses import dataclass
from typing import Any, Literal

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage
from pydantic import BaseModel

from vacancy_aggregator.analyst.models import (
    AnyStructuredWriter,
    create_chat_model,
    create_structured_writer,
)
from vacancy_aggregator.feed_review.schemas import FeedDecisionReply, FeedTriageReply
from vacancy_aggregator.llm.config import ChatCommand, LlmConfig, LLMRequest, Provider
from vacancy_aggregator.llm.secrets import SecretStore
from vacancy_aggregator.prompts import PromptMissing, get_library

ATTEMPTS = 3


class FeedReviewUnavailableError(Exception):
    """The command cannot run: provider, model or key are not configured (409)."""


class FeedReviewError(Exception):
    """The model gave no usable answer after the attempts (502 at the item level)."""


FeedReviewStep = Literal["triage", "decide"]


@dataclass(frozen=True)
class PreparedCommand:
    command: ChatCommand
    provider: Provider
    api_key: str
    steps: dict[FeedReviewStep, LLMRequest]
    prompts: dict[FeedReviewStep, str]


@dataclass(frozen=True)
class TokenUsage:
    input_tokens: int
    output_tokens: int
    cached_input_tokens: int | None = None

    def __add__(self, other: Any) -> "TokenUsage":
        if not isinstance(other, TokenUsage):
            raise TypeError("Can add only instances of TokenUsage")
        return TokenUsage(
            input_tokens=self.input_tokens + other.input_tokens,
            output_tokens=self.output_tokens + other.output_tokens,
            cached_input_tokens=(self.cached_input_tokens or 0) + (other.cached_input_tokens or 0),
        )


@dataclass(frozen=True)
class StepResult[T]:
    reply: T
    usage: TokenUsage


def prepare_command(
    command: ChatCommand, config: LlmConfig, secrets: SecretStore
) -> PreparedCommand:
    if command.kind != "feed_review":
        raise FeedReviewUnavailableError("команда не является разбором ленты")
    if not command.provider or not command.model:
        raise FeedReviewUnavailableError("У команды разбора нет провайдера или модели.")
    provider = config.provider(command.provider)
    if provider is None:
        raise FeedReviewUnavailableError(
            f"Нет провайдера {command.provider!r}: проверьте «Настройки → LLM»."
        )
    found = secrets.resolve(provider)
    if found is None:
        raise FeedReviewUnavailableError(
            f"Не задан ключ API провайдера {provider.title}: «Настройки → LLM»."
        )
    library = get_library()
    fallbacks: dict[FeedReviewStep, str] = {
        "triage": "builtin.feed-review.triage",
        "decide": "builtin.feed-review.decide",
    }
    prompts: dict[FeedReviewStep, str] = {}
    try:
        for step, fallback in fallbacks.items():
            prompts[step] = library.text(config.step(command, step).prompt, fallback)
    except PromptMissing as exc:
        raise FeedReviewUnavailableError(str(exc)) from exc
    steps = {step: config.effective(command, step=step) for step in fallbacks}
    return PreparedCommand(command, provider, found[0], steps, prompts)


def _create_writer[T: BaseModel](
    prepared: PreparedCommand, schema: type[T], step: FeedReviewStep = "triage"
) -> AnyStructuredWriter[T]:
    llm_request = prepared.steps[step]
    model = create_chat_model(
        prepared.provider, prepared.api_key, llm_request.model, llm_request.params
    )
    return create_structured_writer(model, schema)


def extract_usage(
    raw: BaseMessage,
) -> TokenUsage:  # TODO: extract this into a separate helpers module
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

    return TokenUsage(
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cached_input_tokens=int(cached) if cached is not None else None,
    )


def _messages(command: PreparedCommand, step: FeedReviewStep, user_prompt: str) -> list[Any]:
    return [
        SystemMessage(content=command.prompts[step]),
        HumanMessage(content=user_prompt),
    ]


async def _call[T: BaseModel](
    prepared: PreparedCommand,
    step: FeedReviewStep,
    user_prompt: str,
    schema: type[T],
) -> StepResult[T]:
    writer = _create_writer(prepared, schema, step)
    messages = _messages(prepared, step, user_prompt)
    usage = TokenUsage(input_tokens=0, output_tokens=0, cached_input_tokens=0)
    error = "модель не ответила"
    for _ in range(ATTEMPTS):
        try:
            answer = await writer.ainvoke(messages)
        except Exception as exc:  # provider error: another attempt, keep the text
            error = str(exc) or exc.__class__.__name__
            continue
        usage += extract_usage(answer["raw"])
        if answer["parsed"] is None:
            error = f"ответ не по схеме: {answer['parsing_error'] or 'нет вызова'}"
            continue
        return StepResult(answer["parsed"], usage=usage)
    raise FeedReviewError(error)


async def triage(command: PreparedCommand, user_prompt: str) -> StepResult[FeedTriageReply]:
    result = await _call(command, "triage", user_prompt, FeedTriageReply)
    return StepResult(result.reply, result.usage)


async def decide(command: PreparedCommand, user_prompt: str) -> StepResult[FeedDecisionReply]:
    result = await _call(command, "decide", user_prompt, FeedDecisionReply)
    return StepResult(result.reply, result.usage)

"""LangChain models from an analyst preset (spec 025 §6).

The preset's `params` reach the provider as is, as in spec 015 §2.3: for an OpenAI-compatible
provider all of them go in `extra_body` (merged into the request body by the SDK); for Anthropic
the model's own fields (`max_tokens`, `temperature`, `thinking`…) are arguments, the rest goes into
the body through `model_kwargs`. Retries are the graph's (a node retry policy), not the client's.
"""

import json
import logging
from typing import Any

from langchain_anthropic import ChatAnthropic
from langchain_core.language_models import BaseChatModel
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, ValidationError

from vacancy_aggregator.llm.config import Provider, StepPreset

log = logging.getLogger(__name__)

TIMEOUT = 120.0
# ChatAnthropic fields that are request fields too (its `metadata` is LangChain's, not the API's).
_ANTHROPIC_FIELDS = frozenset(
    {"max_tokens", "temperature", "top_p", "top_k", "thinking", "stop_sequences"}
)
# Models that refused a required tool call (thinking ones: Kimi, Anthropic with `thinking`…;
# providers without `required`): asked with `tool_choice="auto"` until the process restarts.
_AUTO_TOOL_CHOICE: set[tuple[str, str]] = set()


def chat_model(provider: Provider, api_key: str, preset: StepPreset) -> BaseChatModel:
    params = {k: v for k, v in preset.params.items() if v is not None}
    if provider.protocol == "anthropic":
        fields = {k: v for k, v in params.items() if k in _ANTHROPIC_FIELDS}
        rest = {k: v for k, v in params.items() if k not in _ANTHROPIC_FIELDS}
        kwargs: dict[str, Any] = {"base_url": provider.base_url} if provider.base_url else {}
        return ChatAnthropic(
            model=preset.model,
            api_key=api_key,
            max_retries=0,
            timeout=TIMEOUT,
            model_kwargs=rest,
            **kwargs,
            **fields,
        )
    return ChatOpenAI(
        model=preset.model,
        api_key=api_key,
        base_url=provider.base_url,
        max_retries=0,
        timeout=TIMEOUT,
        extra_body=params or None,
    )


def refuses_forced_tool(exc: BaseException) -> bool:
    """The provider's 400 about `tool_choice` («… is incompatible with thinking enabled»,
    «`required` is not supported»)."""
    return getattr(exc, "status_code", None) == 400 and "tool_choice" in str(exc).lower()


class ToolWriter:
    """The model of the step `generate_sql` with its tools (spec 025 §6.1): a call is required
    (`tool_choice="any"`, LangChain sends `required` to OpenAI-compatible providers); a model
    that refuses it (a thinking one, a provider without `required`) is asked with
    `tool_choice="auto"` from then on — a reply without a call is an attempt with an error."""

    def __init__(self, model: BaseChatModel) -> None:
        self.model = model
        url = getattr(model, "openai_api_base", None) or getattr(model, "anthropic_api_url", "")
        name = getattr(model, "model_name", None) or getattr(model, "model", "")
        self.key = (str(url), str(name))

    async def ainvoke(self, messages: Any, tools: list[dict[str, Any]]) -> Any:
        if self.key not in _AUTO_TOOL_CHOICE:
            try:
                return await self.model.bind_tools(tools, tool_choice="any").ainvoke(messages)
            except Exception as exc:
                if not refuses_forced_tool(exc):
                    raise
                log.info("%s refuses a required tool call: tool_choice=auto", self.key[1])
                _AUTO_TOOL_CHOICE.add(self.key)
        return await self.model.bind_tools(tools, tool_choice="auto").ainvoke(messages)


def _json_object(text: str) -> Any:
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        return json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return None


def parse_free(message: Any, schema: type[BaseModel]) -> dict[str, Any]:
    """`{raw, parsed, parsing_error}` from a reply the model was free to give: a call of the tool,
    or its arguments as JSON in the text."""
    calls = [c for c in getattr(message, "tool_calls", None) or [] if c["name"] == schema.__name__]
    data = calls[0]["args"] if calls else _json_object(getattr(message, "text", "") or "")
    if data is None:
        error = f"модель ответила текстом, без вызова {schema.__name__}"
        return {"raw": message, "parsed": None, "parsing_error": error}
    try:
        return {"raw": message, "parsed": schema.model_validate(data), "parsing_error": None}
    except ValidationError as exc:
        return {"raw": message, "parsed": None, "parsing_error": str(exc)}


class StructuredWriter:
    """Structured output by a tool call: forced first; a model that refuses it (a thinking one)
    is asked with `tool_choice="auto"` and its reply parsed — a reply without the call is an
    attempt with an error, and the graph tries again."""

    def __init__(self, forced: Any, free: Any, schema: type[BaseModel], key: tuple[str, str]):
        self.forced, self.free, self.schema, self.key = forced, free, schema, key

    async def ainvoke(self, messages: Any) -> dict[str, Any]:
        if self.key not in _AUTO_TOOL_CHOICE:
            try:
                out: dict[str, Any] = await self.forced.ainvoke(messages)
                return out
            except Exception as exc:
                if not refuses_forced_tool(exc):
                    raise
                log.info("%s refuses a forced tool call: tool_choice=auto", self.key[1])
                _AUTO_TOOL_CHOICE.add(self.key)
        return parse_free(await self.free.ainvoke(messages), self.schema)


def structured(model: BaseChatModel, schema: type[BaseModel]) -> Any:
    """A structured writer (the interview's steps, spec 026): `ainvoke(messages)` →
    `{raw, parsed, parsing_error}`; the raw message's
    `usage_metadata` is the step's tokens. A tool call is supported by more providers than a
    JSON schema."""
    if isinstance(model, ChatAnthropic | ChatOpenAI):
        forced = model.with_structured_output(schema, method="function_calling", include_raw=True)
        free = model.bind_tools([schema], tool_choice="auto")
        url = getattr(model, "openai_api_base", None) or getattr(model, "anthropic_api_url", "")
        name = getattr(model, "model_name", None) or getattr(model, "model", "")
        return StructuredWriter(forced, free, schema, (str(url), str(name)))
    return model.with_structured_output(schema, include_raw=True)

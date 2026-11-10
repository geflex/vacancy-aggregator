"""LangChain models from an analyst preset (spec 025 §6).

The preset's `params` reach the provider as is, as in spec 015 §2.3: for an OpenAI-compatible
provider all of them go in `extra_body` (merged into the request body by the SDK); for Anthropic
the model's own fields (`max_tokens`, `temperature`, `thinking`…) are arguments, the rest goes into
the body through `model_kwargs`. Retries are the graph's (a node retry policy), not the client's.
"""

from typing import Any

from langchain_anthropic import ChatAnthropic
from langchain_core.language_models import BaseChatModel
from langchain_core.runnables import Runnable
from langchain_openai import ChatOpenAI
from pydantic import BaseModel

from vacancy_aggregator.llm.config import AnalystPreset, Provider

TIMEOUT = 120.0
# ChatAnthropic fields that are request fields too (its `metadata` is LangChain's, not the API's).
_ANTHROPIC_FIELDS = frozenset(
    {"max_tokens", "temperature", "top_p", "top_k", "thinking", "stop_sequences"}
)


def chat_model(provider: Provider, api_key: str, preset: AnalystPreset) -> BaseChatModel:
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


def structured(model: BaseChatModel, schema: type[BaseModel]) -> Runnable[Any, Any]:
    """Structured output by a tool call: supported by more providers than a JSON schema. The raw
    message comes along — its `usage_metadata` is the step's tokens."""
    if isinstance(model, ChatAnthropic | ChatOpenAI):
        return model.with_structured_output(schema, method="function_calling", include_raw=True)
    return model.with_structured_output(schema, include_raw=True)

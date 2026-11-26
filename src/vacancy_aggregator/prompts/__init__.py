"""The prompt library (spec 050): built-in prompts and own ones in `config/prompts.yaml`."""

from vacancy_aggregator.prompts.builtin import (
    BUILTINS,
    CHAT_BASE,
    DEFAULT_PRESET_PROMPT,
    STEP_BUILTINS,
    STEP_MENTIONS,
    BuiltinPrompt,
    all_builtins,
    builtin,
    builtin_text,
)
from vacancy_aggregator.prompts.library import (
    Library,
    PromptMissing,
    Use,
    get_library,
)
from vacancy_aggregator.prompts.model import (
    BUILTIN_PREFIX,
    Prompt,
    PromptConfig,
    PromptConfigError,
    config_data,
    missing_mentions,
    parse_prompts,
    prompt_data,
)
from vacancy_aggregator.prompts.store import PromptStore, get_prompt_store

__all__ = [
    "BUILTINS",
    "BUILTIN_PREFIX",
    "CHAT_BASE",
    "DEFAULT_PRESET_PROMPT",
    "STEP_BUILTINS",
    "STEP_MENTIONS",
    "BuiltinPrompt",
    "Library",
    "Prompt",
    "PromptConfig",
    "PromptConfigError",
    "PromptMissing",
    "PromptStore",
    "Use",
    "all_builtins",
    "builtin",
    "builtin_text",
    "config_data",
    "get_library",
    "get_prompt_store",
    "missing_mentions",
    "parse_prompts",
    "prompt_data",
]

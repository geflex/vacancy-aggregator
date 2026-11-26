"""The built-in system prompt of the metadata fill step (spec 047 §4.4)."""

from vacancy_aggregator.llm.config import METADATA_STEPS
from vacancy_aggregator.prompts import STEP_BUILTINS, builtin_text

DEFAULT_PROMPTS = {step: builtin_text(STEP_BUILTINS[f"metadata.{step}"]) for step in METADATA_STEPS}

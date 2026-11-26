"""The built-in system prompt of the tailoring step (spec 037 §4.1, §4.3)."""

from vacancy_aggregator.llm.config import TAILOR_STEPS
from vacancy_aggregator.prompts import STEP_BUILTINS, builtin_text

DEFAULT_PROMPTS = {step: builtin_text(STEP_BUILTINS[f"tailor.{step}"]) for step in TAILOR_STEPS}

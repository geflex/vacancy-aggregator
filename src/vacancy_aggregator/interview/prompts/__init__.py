"""The built-in system prompts of the interview steps (spec 026 §9)."""

from vacancy_aggregator.llm.config import INTERVIEW_STEPS
from vacancy_aggregator.prompts import STEP_BUILTINS, builtin_text

DEFAULT_PROMPTS = {
    step: builtin_text(STEP_BUILTINS[f"interview.{step}"]) for step in INTERVIEW_STEPS
}

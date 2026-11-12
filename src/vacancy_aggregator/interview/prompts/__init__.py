"""The built-in system prompts of the interview steps (spec 026 §9)."""

from pathlib import Path

from vacancy_aggregator.llm.config import INTERVIEW_STEPS

DEFAULT_PROMPTS = {
    step: (Path(__file__).parent / f"{step}.txt").read_text(encoding="utf-8")
    for step in INTERVIEW_STEPS
}

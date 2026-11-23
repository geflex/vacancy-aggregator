"""The built-in system prompt of the tailoring step (spec 037 §4.1, §4.3)."""

from pathlib import Path

from vacancy_aggregator.llm.config import TAILOR_STEPS

DEFAULT_PROMPTS = {
    step: (Path(__file__).parent / f"{step}.txt").read_text(encoding="utf-8")
    for step in TAILOR_STEPS
}

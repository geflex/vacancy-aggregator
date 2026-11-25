"""The built-in system prompt of the metadata fill step (spec 047 §4.4)."""

from pathlib import Path

from vacancy_aggregator.llm.config import METADATA_STEPS

DEFAULT_PROMPTS = {
    step: (Path(__file__).parent / f"{step}.txt").read_text(encoding="utf-8")
    for step in METADATA_STEPS
}

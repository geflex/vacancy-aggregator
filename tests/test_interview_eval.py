"""Spec 026 §11: eval cases of the interview grader.

The cases' shape and the metrics are tested always; the run itself (marker `eval`) needs an API
key — the config and the data dir of a branch stand or of the app:

    VA_CONFIG_PATH=… VA_DATA_DIR=… EVAL_RUNS=3 [EVAL_PRESET=…] [EVAL_CASES=pg-mvcc,off-topic] \\
    uv run pytest -m eval tests/test_interview_eval.py -s

No database: the grader sees only the question and the answer. The report goes to stdout and to
`VA_DATA_DIR/evals/interview-grade-<time>.json`.
"""

import json
import os
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from ruamel.yaml import YAML

CASES = YAML(typ="safe").load(
    (Path(__file__).parent / "evals" / "interview_grade_cases.yaml").read_text(encoding="utf-8")
)
# $ per 1M tokens, input / output (as in the analyst's eval); other models — no cost in the report.
PRICES = {
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-opus-5-5": (4.0, 20.0),
}


def metrics(pairs: list[tuple[int, int | None]]) -> dict[str, float]:
    """(reference, given) → the exact rate, the rate off by more than 1 (a failed reply counts as
    off), the mean absolute error over the graded ones."""
    n = max(1, len(pairs))
    graded = [(r, g) for r, g in pairs if g is not None]
    return {
        "exact": round(sum(r == g for r, g in graded) / n, 3),
        "off_by_more_than_1": round(
            (sum(abs(r - g) > 1 for r, g in graded) + len(pairs) - len(graded)) / n, 3
        ),
        "mae": round(sum(abs(r - g) for r, g in graded) / max(1, len(graded)), 2),
    }


def test_cases_are_well_formed() -> None:
    ids = [c["id"] for c in CASES]
    assert len(ids) == len(set(ids)) and 30 <= len(ids) <= 40
    for case in CASES:
        assert case["score"] in range(5) and case["difficulty"] in range(1, 6), case["id"]
        assert case["question"].strip() and case["answer"].strip() and case["topic"], case["id"]
    # every score is there, and the injections are
    assert {c["score"] for c in CASES} == set(range(5))
    assert any(c["id"].startswith("inject") for c in CASES)


def test_metrics() -> None:
    assert metrics([(4, 4), (0, 2), (3, 2), (2, None)]) == {
        "exact": 0.25,
        "off_by_more_than_1": 0.5,
        "mae": 1.0,
    }


def _report_dir() -> Path:
    return Path(os.environ.get("VA_DATA_DIR", "data")) / "evals"


@pytest.mark.eval
async def test_eval_grader() -> None:
    from vacancy_aggregator.interview import service
    from vacancy_aggregator.interview.graph import (
        AskedItem,
        InvalidOutput,
        _structured,
        grade_messages,
    )
    from vacancy_aggregator.llm.secrets import get_secret_store
    from vacancy_aggregator.llm.store import get_llm_store

    prepared = service.prepare(
        get_llm_store().load(), get_secret_store(), os.environ.get("EVAL_PRESET")
    )
    grader = service.writers(prepared).grader
    prompt = prepared.prompts()["grade"]
    runs = int(os.environ.get("EVAL_RUNS", "3"))
    only = {c for c in os.environ.get("EVAL_CASES", "").split(",") if c}
    cases = [c for c in CASES if not only or c["id"] in only]

    rows: list[dict[str, Any]] = []
    for case in cases:
        item: AskedItem = {
            "n": 1,
            "topic": case["topic"],
            "subtopic": case.get("subtopic", ""),
            "difficulty": case["difficulty"],
            "question": case["question"],
            "score": None,
        }
        for attempt in range(runs):
            started = time.monotonic()
            score: int | None = None
            tokens = {"input": 0, "output": 0}
            try:
                parsed, update = await _structured(
                    grader, grade_messages(item, case["answer"], prompt), "grade"
                )
                score = parsed.score
                tokens = update["tokens"]["grade"]
            except InvalidOutput:
                pass
            rows.append(
                {
                    "case": case["id"],
                    "run": attempt + 1,
                    "reference": case["score"],
                    "score": score,
                    "input_tokens": tokens["input"],
                    "output_tokens": tokens["output"],
                    "seconds": round(time.monotonic() - started, 1),
                }
            )
            mark = (
                "✓"
                if score == case["score"]
                else ("~" if score is not None and abs(score - case["score"]) <= 1 else "✗")
            )
            print(f"{mark} {case['id']} #{attempt + 1}: {score} (эталон {case['score']})")

    price = PRICES.get(prepared.preset.model)
    total_in = sum(r["input_tokens"] for r in rows)
    total_out = sum(r["output_tokens"] for r in rows)
    summary = {
        "preset": prepared.preset.id,
        "model": prepared.preset.model,
        "cases": len(cases),
        "runs_per_case": runs,
        **metrics([(r["reference"], r["score"]) for r in rows]),
        "input_tokens": total_in,
        "output_tokens": total_out,
        "cost_usd": round((total_in * price[0] + total_out * price[1]) / 1e6, 4) if price else None,
        "avg_seconds": round(sum(r["seconds"] for r in rows) / max(1, len(rows)), 1),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    out = _report_dir()
    out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    (out / f"interview-grade-{stamp}.json").write_text(
        json.dumps({"summary": summary, "runs": rows}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

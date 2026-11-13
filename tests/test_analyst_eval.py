"""Spec 025 §10: eval cases of the analyst.

The comparison is tested always; the eval run itself (marker `eval`) needs a database with the
`analyst` schema and data (a branch stand: a copy of the dev database), the role's password and an
API key — the same set-up as `va ask`:

    DATABASE_URL=… VA_CONFIG_PATH=… VA_DATA_DIR=… VA_ANALYST_DB_PASSWORD=… \\
    EVAL_RUNS=3 [EVAL_PRESET=…] [EVAL_CASES=remote,top-skills] \\
    uv run pytest -m eval tests/test_analyst_eval.py -s

The report goes to stdout and to `VA_DATA_DIR/evals/analyst-<time>.json`.
"""

import json
import os
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from evals.compare import holds
from ruamel.yaml import YAML

CASES = YAML(typ="safe").load((Path(__file__).parent / "evals" / "analyst_cases.yaml").read_text())
# $ per 1M tokens, input / output (llm-costs.md, 2026-11); other models — no cost in the report.
PRICES = {
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-opus-5-5": (4.0, 20.0),
}


def test_cases_are_well_formed() -> None:
    ids = [c["id"] for c in CASES]
    assert len(ids) == len(set(ids)) and 20 <= len(ids) <= 30
    for case in CASES:
        assert case.get("expect", "answer") in ("answer", "no_answer")
        assert case["question"].strip()
        assert ("sql" in case) == (case.get("expect", "answer") == "answer"), case["id"]


def test_holds() -> None:
    want_cols, want = ["platform", "count"], [["hh", 3], ["tg", 1]]
    # other names, other order of rows, an extra column
    assert holds(["n", "src", "share"], [[1, "tg", 0.25], [3, "hh", 0.75]], want_cols, want)
    assert not holds(["src", "n"], [["hh", 3], ["tg", 2]], want_cols, want)
    assert not holds(["src", "n"], [["hh", 3]], want_cols, want)  # a row is missing
    # order matters for a «top»
    assert holds(["s"], [["Python"], ["SQL"]], ["skill"], [["Python"], ["SQL"]], ordered=True)
    assert not holds(["s"], [["SQL"], ["Python"]], ["skill"], [["Python"], ["SQL"]], ordered=True)
    # some reference columns only; an average the agent rounded
    assert holds(["skill"], [["Go"]], ["skill", "n"], [["Go", 7]], columns=["skill"])
    assert holds(["avg"], [[312346]], ["avg"], [[312345.67]], tolerance=0.01)
    assert not holds(["avg"], [[312346]], ["avg"], [[312345.67]])
    assert holds(["n"], [["12"]], ["count"], [[12]])  # a number as text


def _report_dir() -> Path:
    return Path(os.environ.get("VA_DATA_DIR", "data")) / "evals"


@pytest.mark.eval
async def test_eval_run() -> None:
    from vacancy_aggregator.analyst import service
    from vacancy_aggregator.config import get_env
    from vacancy_aggregator.config.store import ConfigStore
    from vacancy_aggregator.db.session import get_sessionmaker
    from vacancy_aggregator.llm.secrets import get_secret_store
    from vacancy_aggregator.llm.store import get_llm_store
    from vacancy_aggregator.skills import get_skill_store

    env = get_env()
    settings = ConfigStore(env.config_path).settings
    prepared = service.prepare(
        get_llm_store().load(),
        get_secret_store(),
        env,
        settings.analyst,
        os.environ.get("EVAL_PRESET"),
    )
    runs = int(os.environ.get("EVAL_RUNS", "3"))
    only = {c for c in os.environ.get("EVAL_CASES", "").split(",") if c}
    cases = [c for c in CASES if not only or c["id"] in only]
    sandbox = service.make_sandbox(prepared)
    registry = get_skill_store().load()
    factory = get_sessionmaker()

    rows: list[dict[str, Any]] = []
    for case in cases:
        reference = None
        if "sql" in case:
            from vacancy_aggregator.analyst.match import match_settings
            from vacancy_aggregator.analyst.places import places_settings
            from vacancy_aggregator.analyst.validate import validate
            from vacancy_aggregator.places.store import current_places

            checked = validate(case["sql"])  # a broken reference is the case's bug: fail loudly
            extra = places_settings(current_places(), checked.virtual_views)
            async with factory() as s:
                extra |= await match_settings(s, registry, checked.virtual_views)
            reference = await sandbox.run(checked.sql, extra)
        for attempt in range(runs):
            final: dict[str, Any] = {}
            attempts = 0
            started = time.monotonic()
            async for event in service.run_stream(factory, prepared, case["question"], registry):
                attempts += "attempt" in event
                final.update(event)
            result = final.get("result") or {}
            if case.get("expect") == "no_answer":
                ok = final.get("status") == "no_answer"
            else:
                assert reference is not None
                ok = final.get("status") == "done" and holds(
                    result.get("columns", []),
                    result.get("rows", []),
                    reference.columns,
                    reference.rows,
                    ordered=case.get("ordered", False),
                    columns=case.get("columns"),
                    tolerance=case.get("tolerance", 0.0),
                )
            tokens = final.get("tokens") or {"input": 0, "output": 0}
            rows.append(
                {
                    "case": case["id"],
                    "run": attempt + 1,
                    "ok": ok,
                    "status": final.get("status"),
                    "attempts": attempts,
                    "input_tokens": tokens["input"],
                    "output_tokens": tokens["output"],
                    "seconds": round(time.monotonic() - started, 1),
                    "run_id": final.get("run_id"),
                    "sql": final.get("sql"),
                }
            )
            mark = "✓" if ok else "✗"
            print(f"{mark} {case['id']} #{attempt + 1}: {final.get('status')} · {tokens}")

    price = PRICES.get(prepared.preset.model)
    total_in = sum(r["input_tokens"] for r in rows)
    total_out = sum(r["output_tokens"] for r in rows)
    summary = {
        "preset": prepared.preset.id,
        "model": prepared.preset.model,
        "cases": len(cases),
        "runs_per_case": runs,
        "success_rate": round(sum(r["ok"] for r in rows) / max(1, len(rows)), 3),
        "cases_always_ok": sum(all(r["ok"] for r in rows if r["case"] == c["id"]) for c in cases),
        "input_tokens": total_in,
        "output_tokens": total_out,
        "cost_usd": round((total_in * price[0] + total_out * price[1]) / 1e6, 4) if price else None,
        "avg_seconds": round(sum(r["seconds"] for r in rows) / max(1, len(rows)), 1),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    out = _report_dir()
    out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    (out / f"analyst-{stamp}.json").write_text(
        json.dumps({"summary": summary, "runs": rows}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

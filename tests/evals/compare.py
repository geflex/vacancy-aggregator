"""Does the agent's result hold the reference's rows (spec 025 §10)."""

from collections.abc import Sequence
from itertools import permutations
from typing import Any


def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            return None
    return None


def same(a: Any, b: Any, tolerance: float) -> bool:
    """`b` — the reference value."""
    x, y = _number(a), _number(b)
    if x is not None and y is not None:
        return abs(x - y) <= tolerance * max(1.0, abs(y)) + 1e-9
    if isinstance(a, str) and isinstance(b, str):
        return a.strip().casefold() == b.strip().casefold()
    return bool(a == b)


def _key(row: Sequence[Any]) -> tuple[str, ...]:
    out = []
    for v in row:
        n = _number(v)
        out.append(f"{n:.6g}" if n is not None else str(v).strip().casefold())
    return tuple(out)


def _rows_match(got: list[list[Any]], want: list[list[Any]], ordered: bool, tol: float) -> bool:
    if len(got) != len(want):
        return False
    if not ordered:
        got, want = sorted(got, key=_key), sorted(want, key=_key)
    return all(
        same(g, w, tol)
        for gr, wr in zip(got, want, strict=True)
        for g, w in zip(gr, wr, strict=True)
    )


def holds(
    got_columns: list[str],
    got_rows: list[list[Any]],
    want_columns: list[str],
    want_rows: list[list[Any]],
    *,
    ordered: bool = False,
    columns: list[str] | None = None,
    tolerance: float = 0.0,
) -> bool:
    """Some columns of the agent's result, one for each compared reference column, hold the same
    rows. The names do not matter: the agent names its columns as it likes."""
    wanted = [want_columns.index(c) for c in columns] if columns else list(range(len(want_columns)))
    want = [[r[i] for i in wanted] for r in want_rows]
    if not got_columns or len(wanted) > len(got_columns):
        return False
    for chosen in permutations(range(len(got_columns)), len(wanted)):
        got = [[r[i] for i in chosen] for r in got_rows]
        if _rows_match(got, want, ordered, tolerance):
            return True
    return False

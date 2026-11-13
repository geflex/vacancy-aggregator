"""Routes only parse the request, call the domain and shape the answer (spec 027 §3.1): no
database work in `api/routes`. Imports of `sqlalchemy` there are checked by import-linter
(`pyproject.toml`); this test catches the calls on the session a route is handed."""

import ast
from pathlib import Path

ROUTES = Path(__file__).parents[1] / "src" / "vacancy_aggregator" / "api" / "routes"
SESSION_CALLS = {
    "execute", "scalar", "scalars", "get", "get_one", "add", "add_all", "delete", "flush",
    "refresh", "stream", "stream_scalars", "merge", "run_sync", "begin", "begin_nested",
}  # fmt: skip
SESSION_NAMES = {"session"}


def _session_calls(path: Path) -> list[str]:
    found = []
    for node in ast.walk(ast.parse(path.read_text())):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in SESSION_CALLS
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id in SESSION_NAMES
        ):
            found.append(f"{path.relative_to(ROUTES)}:{node.lineno} session.{node.func.attr}")
    return found


def test_routes_do_not_touch_the_database() -> None:
    found = [call for path in sorted(ROUTES.rglob("*.py")) for call in _session_calls(path)]
    assert found == []

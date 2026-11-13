"""The check of the model's query before it runs (spec 025 §5 p.3). Pure.

One read-only query over the views of schema `analyst`, without functions that act on the server.
The role and the read-only transaction stop the rest; this check gives the model a clear reason
instead of a permission error, and keeps it from reading the system catalogs.
"""

from dataclasses import dataclass

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError

SCHEMA = "analyst"
VIEWS = frozenset(
    {
        "vacancies",
        "vacancy_skills",
        "vacancy_specializations",
        "vacancy_work_formats",
        "vacancy_places",
        "places",
        "vacancy_tags",
        "vacancy_contacts",
        "vacancy_platform_fields",
        "companies",
        "sources",
        "runs",
        "vacancy_match",
        "vacancy_missing_skills",
        "vacancy_short_skills",
    }
)
# Filled per run from Python (spec 025 §3.1, §3.2).
MATCH_VIEWS = frozenset({"vacancy_match", "vacancy_missing_skills", "vacancy_short_skills"})
VIRTUAL_VIEWS = MATCH_VIEWS | {"places"}

# Node types that change something or are not a plain query.
_FORBIDDEN_NODES: tuple[type[exp.Expression], ...] = tuple(
    t
    for t in (
        getattr(exp, name, None)
        for name in (
            "Insert",
            "Update",
            "Delete",
            "Merge",
            "Create",
            "Drop",
            "Alter",
            "Command",
            "Into",
            "Lock",
            "Copy",
            "Set",
            "Transaction",
            "Commit",
            "Rollback",
        )
    )
    if isinstance(t, type)
)
_FORBIDDEN_PREFIXES = ("pg_", "dblink", "lo_", "set_config", "txid_", "brin_", "gin_")
_FORBIDDEN_SUFFIXES = ("_to_xml", "_to_xmlschema", "_to_xml_and_xmlschema")


class SqlError(ValueError):
    """Why the query is refused; goes back to the model as feedback."""


@dataclass(frozen=True)
class Checked:
    sql: str  # as written, without a trailing semicolon
    views: frozenset[str]  # the analyst views it reads
    virtual_views: frozenset[str]  # of them, the ones filled per run


def _function_name(node: exp.Func) -> str:
    name = node.name if isinstance(node, exp.Anonymous) else node.sql_name()
    return name.lower()


def _forbidden_function(name: str) -> bool:
    return name.startswith(_FORBIDDEN_PREFIXES) or name.endswith(_FORBIDDEN_SUFFIXES)


def validate(sql: str) -> Checked:
    text = sql.strip().rstrip(";").strip()
    if not text:
        raise SqlError("пустой запрос")
    try:
        trees = [t for t in sqlglot.parse(text, read="postgres") if t is not None]
    except ParseError as exc:
        raise SqlError(f"запрос не разбирается: {str(exc).splitlines()[0]}") from exc
    if len(trees) != 1:
        raise SqlError("нужен ровно один запрос")
    tree = trees[0]
    if not isinstance(tree, exp.Query):
        raise SqlError("разрешены только запросы SELECT (можно с WITH)")
    for node in tree.walk():
        if isinstance(node, _FORBIDDEN_NODES):
            raise SqlError(f"недопустимо в запросе: {type(node).__name__.upper()}")
        if isinstance(node, exp.Placeholder | exp.Parameter):
            raise SqlError("параметры ($1, ?) недопустимы: подставьте значения в запрос")
        if isinstance(node, exp.Dot) and node.find(exp.Func):
            raise SqlError("функции со схемой (schema.func) недопустимы")
        if isinstance(node, exp.Func) and _forbidden_function(name := _function_name(node)):
            raise SqlError(f"функция {name} недопустима")

    ctes = {cte.alias_or_name.lower() for cte in tree.find_all(exp.CTE)}
    views: set[str] = set()
    for table in tree.find_all(exp.Table):
        if isinstance(table.this, exp.Func):  # a table function: checked as a function
            continue
        name, db = table.name.lower(), table.db.lower()
        if table.catalog:
            raise SqlError(f"таблица {table.sql()} недоступна")
        if db and db != SCHEMA:
            raise SqlError(f"схема {db} недоступна: только {SCHEMA}")
        if not db and name in ctes:
            continue
        if name not in VIEWS:
            raise SqlError(
                f"нет таблицы {name}; доступны: {', '.join(sorted(VIEWS))} (схема {SCHEMA})"
            )
        views.add(name)
    return Checked(sql=text, views=frozenset(views), virtual_views=frozenset(views & VIRTUAL_VIEWS))

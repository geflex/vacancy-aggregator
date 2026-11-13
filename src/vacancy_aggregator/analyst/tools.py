"""The tools of the step `generate_sql` (spec 025 §4.1) and the parsing of the model's calls.

Pure. Three tools, each with its own strict schema: `run_sql`, `lookup`, `cannot_answer`. With
`tool_choice="auto"` (§6.1) the model may answer with the arguments as JSON in the text: the tool
is told by its fields.
"""

import json
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from vacancy_aggregator.analyst.lookup import Dictionary


class RunSql(BaseModel):
    reasoning: str = Field(description="Одно-два предложения: какие таблицы и фильтры и почему.")
    sql: str = Field(description="Один запрос SELECT (можно с WITH) к схеме analyst.")


class Lookup(BaseModel):
    dictionary: Dictionary = Field(description="Справочник.")
    query: str = Field(
        "",
        description="Часть названия или синоним (moscow, postgres); пусто — самые частые.",
    )


class CannotAnswer(BaseModel):
    reason: str = Field(description="Почему по этим данным ответить нельзя.")


TOOLS: dict[str, type[BaseModel]] = {
    "run_sql": RunSql,
    "lookup": Lookup,
    "cannot_answer": CannotAnswer,
}
DESCRIPTIONS = {
    "run_sql": "Выполнить запрос, отвечающий на вопрос. Результат увидит пользователь.",
    "lookup": (
        "Найти значения в справочнике (источники, места, навыки, специализации, компании,"
        " теги, поля площадок), как они записаны в базе, с числом вакансий. Для написания"
        " значений в фильтрах; несколько поисков можно сделать за один ход."
    ),
    "cannot_answer": "Сказать, что по этим данным ответить нельзя (нет таких сведений).",
}
# A tool's arguments in the text are told by a field only it has.
_BY_FIELD = (("sql", "run_sql"), ("dictionary", "lookup"), ("reason", "cannot_answer"))


def tool_specs(names: list[str]) -> list[dict[str, Any]]:
    """The tools as functions (the OpenAI format, LangChain converts it for Anthropic)."""
    return [
        {
            "type": "function",
            "function": {
                "name": name,
                "description": DESCRIPTIONS[name],
                "parameters": TOOLS[name].model_json_schema(),
            },
        }
        for name in names
    ]


@dataclass(frozen=True)
class Call:
    name: str
    args: Any  # the tool's model; None if `error`
    error: str | None
    id: str | None  # None: arguments from the text, not a call


def _json_object(text: str) -> Any:
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        return json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return None


def _call(name: str, data: Any, call_id: str | None, offered: list[str]) -> Call:
    if name not in offered:
        known = ", ".join(offered)
        return Call(name, None, f"инструмента {name} сейчас нет; доступны: {known}", call_id)
    try:
        return Call(name, TOOLS[name].model_validate(data), None, call_id)
    except ValidationError as exc:
        return Call(name, None, f"аргументы {name} не по схеме: {exc}", call_id)


def parse_calls(message: Any, offered: list[str]) -> list[Call]:
    """The model's calls in order; a broken one — with `error` (it still needs a reply)."""
    calls = [
        _call(c["name"], c["args"], c.get("id"), offered)
        for c in getattr(message, "tool_calls", None) or []
    ]
    calls += [
        Call(c.get("name") or "?", None, f"аргументы не разобрать: {c.get('error')}", c.get("id"))
        for c in getattr(message, "invalid_tool_calls", None) or []
    ]
    if calls:
        return calls
    data = _json_object(getattr(message, "text", "") or "")
    if isinstance(data, dict):
        name = next((tool for field, tool in _BY_FIELD if field in data), None)
        if name is not None:
            return [_call(name, data, None, offered)]
    return []

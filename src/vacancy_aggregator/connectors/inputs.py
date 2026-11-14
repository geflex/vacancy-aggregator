"""Parsing stored input data again with the current code (spec 028 §3.5).

A vacancy's data changes either because the platform changed it or because our parsing did. The
old input data parsed by today's code tells them apart: what still differs from the new data is
the platform's change. No browser and no network: every connector parses ready data.
"""

import importlib
from typing import Any

from vacancy_aggregator.connectors.followed import Target, apply_followed, load
from vacancy_aggregator.connectors.registry import module_of
from vacancy_aggregator.vacancy import NormalizedVacancy


def reparse(inputs: dict[str, Any]) -> NormalizedVacancy | None:
    """The vacancy its input data gives now; None if they are no vacancy (any more).

    Raises whatever the parser raises on data it can't read: the caller logs it.
    """
    if inputs["parser"] == "follow":
        return _reparse_followed(inputs)
    module = importlib.import_module(module_of(inputs["parser"]))
    item: NormalizedVacancy | None = module.from_inputs(inputs)
    return item


def _reparse_followed(inputs: dict[str, Any]) -> NormalizedVacancy | None:
    post = reparse(inputs["post"])
    if post is None:
        return None
    if inputs["data"] is not None:
        data = reparse(inputs["data"])
        if data is None:
            return None
    else:
        data = load(inputs["data_item"])
    target = Target(**inputs["target"])
    data.external_id = target.external_id
    return apply_followed(post, data, target)

"""Platform name -> connector."""

import importlib
from typing import Any

from vacancy_aggregator.config.models import SourceConfig, WebSource
from vacancy_aggregator.connectors.base import Connector, ConnectorError

# platform -> "module:Class", imported lazily (Playwright/Telethon load only when needed)
_CONNECTORS = {
    "telegram": "vacancy_aggregator.connectors.telegram:TelegramConnector",
    "talanto": "vacancy_aggregator.connectors.talanto:TalantoConnector",
    "hirify": "vacancy_aggregator.connectors.hirify:HirifyConnector",
    "rvc": "vacancy_aggregator.connectors.rvc:RvcConnector",
    "hh": "vacancy_aggregator.connectors.hh:HhConnector",
}


def get_connector(platform: str) -> Connector:
    try:
        module_name, class_name = _CONNECTORS[platform].split(":")
    except KeyError:
        raise ConnectorError(f"неизвестная платформа {platform!r}") from None
    return getattr(importlib.import_module(module_name), class_name)()


def _label(value: Any) -> str:
    return ", ".join(map(str, value)) if isinstance(value, list) else str(value)


def search_urls(source: SourceConfig) -> list[tuple[str, str]]:
    """(label, url) of the first search page of every preset (003 §2.1); none for telegram."""
    if not isinstance(source, WebSource):
        return []
    module = importlib.import_module(_CONNECTORS[source.platform].split(":")[0])
    presets = [p.model_dump(exclude_unset=True) for p in source.param_presets]
    result = []
    for i, params in enumerate(source.search_params()):
        own = presets[i] if presets else {}
        label = "; ".join(f"{k}: {_label(v)}" for k, v in own.items() if v is not None)
        result.append((label or "выдача", module.search_url(params)))
    return result

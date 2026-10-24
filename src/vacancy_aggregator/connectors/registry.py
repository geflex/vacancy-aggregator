"""Platform name -> connector."""

import importlib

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
        cls = getattr(importlib.import_module(module_name), class_name)
    except (KeyError, ModuleNotFoundError, AttributeError):
        raise ConnectorError(f"коннектор для платформы {platform!r} ещё не реализован") from None
    return cls()

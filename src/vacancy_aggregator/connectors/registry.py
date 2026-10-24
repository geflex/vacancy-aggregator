"""Platform name -> connector."""

from collections.abc import Callable

from vacancy_aggregator.connectors.base import Connector, ConnectorError


def _telegram() -> Connector:
    from vacancy_aggregator.connectors.telegram import TelegramConnector

    return TelegramConnector()


_FACTORIES: dict[str, Callable[[], Connector]] = {
    "telegram": _telegram,
}


def get_connector(platform: str) -> Connector:
    try:
        return _FACTORIES[platform]()
    except KeyError:
        raise ConnectorError(f"коннектор для платформы {platform!r} ещё не реализован") from None

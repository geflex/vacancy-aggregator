from collections.abc import Callable

from vacancy_aggregator.connectors.base import Connector

type ConnectorFactory = Callable[[str], Connector]

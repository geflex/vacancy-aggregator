"""Settings: `config/settings.yaml` (models, load/save) and secrets from `.env`."""

from vacancy_aggregator.config.env import EnvSettings, get_env
from vacancy_aggregator.config.loader import ConfigError, LoadedConfig, load_config, parse_config
from vacancy_aggregator.config.models import (
    PLATFORMS,
    Settings,
    SourceConfig,
    parse_duration,
    parse_window,
)

__all__ = [
    "PLATFORMS",
    "ConfigError",
    "EnvSettings",
    "LoadedConfig",
    "Settings",
    "SourceConfig",
    "get_env",
    "load_config",
    "parse_config",
    "parse_duration",
    "parse_window",
]

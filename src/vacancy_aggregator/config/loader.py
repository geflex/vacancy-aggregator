"""Load `settings.yaml` keeping the round-trip document (comments, key order) for later saves."""

import copy
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import ValidationError
from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap
from ruamel.yaml.error import YAMLError

from vacancy_aggregator.config.models import Settings

log = logging.getLogger(__name__)


class ConfigError(Exception):
    """settings.yaml is missing, is not valid YAML or does not match the schema."""

    def __init__(self, path: Path, errors: list[str]) -> None:
        self.path = path
        self.errors = errors
        super().__init__(f"{path}: " + "; ".join(errors))


@dataclass(frozen=True)
class LoadedConfig:
    settings: Settings
    document: CommentedMap
    path: Path
    # Unknown keys, ignored (spec §9): `sources.2.shedule: неизвестный ключ, игнорируется`.
    warnings: list[str] = field(default_factory=list)


def make_yaml() -> YAML:
    yaml = YAML()  # round-trip mode
    yaml.preserve_quotes = True
    yaml.indent(mapping=2, sequence=4, offset=2)
    return yaml


def format_validation_error(exc: ValidationError) -> list[str]:
    return [
        f"{'.'.join(str(p) for p in err['loc']) or '<root>'}: {err['msg']}" for err in exc.errors()
    ]


def _drop_key(data: Any, loc: tuple[Any, ...]) -> list[Any] | None:
    """Delete the key at a pydantic error location; return its path in the file (None if absent).

    Locations of discriminated unions contain the tag (`sources.2.rvc.foo`): it is not a key of
    the data, so it is skipped.
    """
    node, path = data, list[Any]()
    for i, part in enumerate(loc):
        last = i == len(loc) - 1
        if isinstance(node, dict) and part in node:
            if last:
                del node[part]
                return [*path, part]
            node = node[part]
        elif isinstance(node, list) and isinstance(part, int) and 0 <= part < len(node):
            node = node[part]
        elif isinstance(part, str) and not last:
            continue  # union tag
        else:
            return None
        path.append(part)
    return None


def validate_settings(data: Any) -> tuple[Settings, list[str]]:
    """Validate; unknown keys are dropped with a warning instead of failing (spec §9)."""
    try:
        return Settings.model_validate(data), []
    except ValidationError as exc:
        extra = [err for err in exc.errors() if err["type"] == "extra_forbidden"]
        if not extra:
            raise
    data = copy.deepcopy(data)
    warnings = []
    for err in extra:
        path = _drop_key(data, tuple(err["loc"]))
        if path is not None:
            warnings.append(f"{'.'.join(map(str, path))}: неизвестный ключ, игнорируется")
    # Raises again with the remaining (real) errors only.
    return Settings.model_validate(data), warnings


def parse_config(text: str, path: Path) -> LoadedConfig:
    try:
        document = make_yaml().load(text)
    except YAMLError as exc:
        raise ConfigError(path, [f"invalid YAML: {exc}"]) from exc
    if not isinstance(document, CommentedMap):
        raise ConfigError(path, ["top level must be a mapping"])
    try:
        settings, warnings = validate_settings(document)
    except ValidationError as exc:
        raise ConfigError(path, format_validation_error(exc)) from exc
    for warning in warnings:
        log.warning("%s: %s", path, warning)
    return LoadedConfig(settings=settings, document=document, path=path, warnings=warnings)


def load_config(path: Path) -> LoadedConfig:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise ConfigError(path, ["file not found"]) from exc
    return parse_config(text, path)

"""Load `settings.yaml` keeping the round-trip document (comments, key order) for later saves."""

from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError
from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap
from ruamel.yaml.error import YAMLError

from vacancy_aggregator.config.models import Settings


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


def make_yaml() -> YAML:
    yaml = YAML()  # round-trip mode
    yaml.preserve_quotes = True
    yaml.indent(mapping=2, sequence=4, offset=2)
    return yaml


def format_validation_error(exc: ValidationError) -> list[str]:
    return [
        f"{'.'.join(str(p) for p in err['loc']) or '<root>'}: {err['msg']}" for err in exc.errors()
    ]


def parse_config(text: str, path: Path) -> LoadedConfig:
    try:
        document = make_yaml().load(text)
    except YAMLError as exc:
        raise ConfigError(path, [f"invalid YAML: {exc}"]) from exc
    if not isinstance(document, CommentedMap):
        raise ConfigError(path, ["top level must be a mapping"])
    try:
        settings = Settings.model_validate(document)
    except ValidationError as exc:
        raise ConfigError(path, format_validation_error(exc)) from exc
    return LoadedConfig(settings=settings, document=document, path=path)


def load_config(path: Path) -> LoadedConfig:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise ConfigError(path, ["file not found"]) from exc
    return parse_config(text, path)

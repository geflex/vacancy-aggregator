"""`config/llm.yaml`: loading by mtime and edits from the UI (spec 055 §3).

Like `skills.yaml`: a file with errors does not replace the config in use (the last valid one
stays, the errors are reported); edits go into the round-trip document, so comments survive.
"""

import hashlib
from functools import lru_cache
from pathlib import Path
from typing import Any

from ruamel.yaml.comments import CommentedMap
from ruamel.yaml.error import YAMLError

from vacancy_aggregator.config.env import get_env
from vacancy_aggregator.config.loader import make_yaml
from vacancy_aggregator.config.store import (
    StaleConfigError,
    dump,
    merge_into,
    to_plain,
    write_atomic,
)
from vacancy_aggregator.llm.config import (
    ChatCommand,
    LlmConfig,
    LlmConfigError,
    Provider,
    Step,
    parse_config,
    prompt_binding_errors,
    validate_prompts,
    warnings,
)
from vacancy_aggregator.prompts import get_library


def _clean(data: dict[str, Any]) -> dict[str, Any]:
    """Drop empty optional keys, so the file stays short."""
    return {k: v for k, v in data.items() if v not in (None, "", {}, [])}


def provider_data(provider: Provider) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": provider.id,
        **({"name": provider.name} if provider.name else {}),
        "protocol": provider.protocol,
        **({"base_url": provider.base_url} if provider.base_url else {}),
        **({"api_key_env": provider.api_key_env} if provider.api_key_env else {}),
        **({"pdf_input": True} if provider.pdf_input else {}),
        **({"params": dict(provider.params)} if provider.params else {}),
    }
    if provider.models:
        data["models"] = [
            _clean(
                {
                    "id": model.id,
                    "name": model.name,
                    "pdf_input": model.pdf_input,
                    "context": model.context,
                    "reasoning": model.reasoning,
                }
            )
            for model in provider.models
        ]
    return data


def step_data(step: Step) -> dict[str, Any]:
    return _clean(
        {
            "prompt": step.prompt,
            "model": step.model,
            "params": dict(step.params) if step.params else {},
        }
    )


def command_data(command: ChatCommand) -> dict[str, Any]:
    data: dict[str, Any] = {"id": command.id, "kind": command.kind}
    if command.name:
        data["name"] = command.name
    if command.description:
        data["description"] = command.description
    if not command.enabled:
        data["enabled"] = False
    if command.in_chat is not None:
        data["in_chat"] = command.in_chat
    if command.provider:
        data["provider"] = command.provider
    if command.model:
        data["model"] = command.model
    if command.params:
        data["params"] = dict(command.params)
    if command.prompt:
        data["prompt"] = command.prompt
    if command.context:
        data["context"] = list(command.context)
    if not command.history:
        data["history"] = False
    if command.lang != "auto":
        data["lang"] = command.lang
    if command.steps:
        data["steps"] = {name: step_data(step) for name, step in command.steps.items()}
    if command.review is not None:
        data["review"] = command.review.model_dump(mode="json")
    return data


def config_data(config: LlmConfig) -> dict[str, Any]:
    data: dict[str, Any] = {
        "providers": [provider_data(p) for p in config.providers],
        "commands": [command_data(c) for c in config.commands],
    }
    defaults = _clean(
        {
            **({"chat": config.defaults.chat.model_dump()} if config.defaults.chat else {}),
            "cover_letter": config.defaults.cover_letter,
            "tailor": config.defaults.tailor,
            "interview": config.defaults.interview,
            "analyst": config.defaults.analyst,
            "metadata": config.defaults.metadata,
        }
    )
    if defaults:
        data["defaults"] = defaults
    data["limits"] = config.limits.model_dump()
    return data


class LlmStore:
    def __init__(self, path: Path, chat_path: Path | None = None) -> None:
        self.path = path
        # The old separate chat file: its presence means the config was not migrated (055 §10).
        self.chat_path = chat_path
        self._stamp: tuple[int, int, int] | None = None
        self._config = LlmConfig()
        self._errors: list[str] = []
        self._warnings: list[str] = []

    def _read(self) -> str | None:
        try:
            return self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None

    def _parse(self, text: str | None) -> tuple[CommentedMap | None, LlmConfig]:
        if text is None:
            return None, LlmConfig()
        try:
            doc = make_yaml().load(text)
        except YAMLError as exc:
            raise LlmConfigError([f"невалидный YAML: {exc}"]) from exc
        if doc is not None and not isinstance(doc, CommentedMap):
            raise LlmConfigError(["ожидается словарь с providers, commands, defaults и limits"])
        config = parse_config(to_plain(doc))
        library = get_library()
        if errors := validate_prompts(config, library):
            raise LlmConfigError(errors)
        if errors := prompt_binding_errors(config, library):
            raise LlmConfigError(errors)
        return doc, config

    def load(self) -> LlmConfig:
        """The config in use; re-read when the file changes."""
        try:
            st = self.path.stat()
            stamp: tuple[int, int, int] | None = (st.st_mtime_ns, st.st_size, st.st_ino)
        except FileNotFoundError:
            stamp = None
        if stamp != self._stamp or stamp is None:
            self._stamp = stamp
            try:
                if self.chat_path is not None and self.chat_path.exists():
                    raise LlmConfigError(
                        [
                            f"{self.chat_path.name} переехал в llm.yaml: команды теперь в "
                            "разделе commands; выполните `va llm migrate`"
                        ]
                    )
                _, self._config = self._parse(self._read())
                self._errors = []
                self._warnings = warnings(self._config)
            except LlmConfigError as exc:
                self._errors = exc.errors  # the previous config stays
        return self._config

    @property
    def config(self) -> LlmConfig:
        return self.load()

    @property
    def errors(self) -> list[str]:
        self.load()
        return self._errors

    @property
    def warnings(self) -> list[str]:
        self.load()
        return self._warnings

    def version(self) -> str:
        return hashlib.sha256((self._read() or "").encode()).hexdigest()[:16]

    def check_version(self, expected: str | None) -> None:
        if expected is not None and expected != self.version():
            raise StaleConfigError(self.path)

    def raw(self) -> str:
        return self._read() or ""

    def save_raw(self, text: str) -> LlmConfig:
        """The whole file from the settings' YAML tab: checked as on load, saved as typed."""
        _, config = self._parse(text)  # raises: the file stays as it was
        write_atomic(self.path, text)
        self._stamp, self._config, self._errors = None, config, []
        self._warnings = warnings(config)
        return config

    def _edit(self, change: Any) -> LlmConfig:
        doc, _ = self._parse(self._read())  # the file's own errors refuse the edit
        if doc is None:
            doc = CommentedMap()
        change(doc)
        library = get_library()
        config = parse_config(to_plain(doc))  # raises: the file stays as it was
        if errors := validate_prompts(config, library):
            raise LlmConfigError(errors)
        if errors := prompt_binding_errors(config, library):
            raise LlmConfigError(errors)
        write_atomic(self.path, dump(doc))
        self._stamp, self._config, self._errors = None, config, []
        self._warnings = warnings(config)
        return config

    def save(self, data: dict[str, Any]) -> LlmConfig:
        """The whole document (providers, commands, defaults, limits) from the settings tab."""
        library = get_library()
        config = parse_config(data)  # validate before touching the file
        if errors := validate_prompts(config, library):
            raise LlmConfigError(errors)
        if errors := prompt_binding_errors(config, library):
            raise LlmConfigError(errors)
        return self._edit(lambda doc: merge_into(doc, data))


@lru_cache
def get_llm_store() -> LlmStore:
    env = get_env()
    return LlmStore(env.llm_path, env.llm_path.parent / "chat.yaml")

"""`config/prompts.yaml`: loading by mtime and edits from the UI (spec 050 §3.1).

As `llm.yaml`: a file with errors does not replace the config in use (the last valid one stays,
the errors are reported); edits go into the round-trip document, so comments survive.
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
from vacancy_aggregator.prompts.model import PromptConfig, PromptConfigError, parse_prompts


class PromptStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._stamp: tuple[int, int, int] | None = None
        self._config = PromptConfig()
        self._errors: list[str] = []

    def _read(self) -> str | None:
        try:
            return self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None

    def _parse(self, text: str | None) -> tuple[CommentedMap | None, PromptConfig]:
        if text is None:
            return None, PromptConfig()
        try:
            doc = make_yaml().load(text)
        except YAMLError as exc:
            raise PromptConfigError([f"невалидный YAML: {exc}"]) from exc
        if doc is not None and not isinstance(doc, CommentedMap):
            raise PromptConfigError(["ожидается словарь с prompts"])
        return doc, parse_prompts(to_plain(doc))

    def load(self) -> PromptConfig:
        """The config in use; re-read when the file changes."""
        try:
            st = self.path.stat()
            stamp: tuple[int, int, int] | None = (st.st_mtime_ns, st.st_size, st.st_ino)
        except FileNotFoundError:
            stamp = None
        if stamp != self._stamp or stamp is None:
            self._stamp = stamp
            try:
                _, self._config = self._parse(self._read())
                self._errors = []
            except PromptConfigError as exc:
                self._errors = exc.errors  # the previous config stays
        return self._config

    @property
    def config(self) -> PromptConfig:
        return self.load()

    @property
    def errors(self) -> list[str]:
        self.load()
        return self._errors

    def version(self) -> str:
        return hashlib.sha256((self._read() or "").encode()).hexdigest()[:16]

    def check_version(self, expected: str | None) -> None:
        if expected is not None and expected != self.version():
            raise StaleConfigError(self.path)

    def raw(self) -> str:
        return self._read() or ""

    def parse_text(self, text: str) -> PromptConfig:
        """The document as a config; raises `PromptConfigError` without touching the file."""
        _, config = self._parse(text)
        return config

    def save_raw(self, text: str) -> PromptConfig:
        _, config = self._parse(text)  # raises: the file stays as it was
        write_atomic(self.path, text)
        self._stamp, self._config, self._errors = None, config, []
        return config

    def save(self, data: dict[str, Any]) -> PromptConfig:
        """The whole document from the settings tab."""
        parse_prompts(data)  # validate before touching the file
        doc, _ = self._parse(self._read())
        if doc is None:
            doc = CommentedMap()
        merge_into(doc, data)
        config = parse_prompts(to_plain(doc))
        write_atomic(self.path, dump(doc))
        self._stamp, self._config, self._errors = None, config, []
        return config


@lru_cache
def get_prompt_store() -> PromptStore:
    return PromptStore(get_env().prompts_path)

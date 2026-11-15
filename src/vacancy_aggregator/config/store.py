"""Reading and saving settings.yaml from the API (plan §7).

Saves merge the edited JSON into the round-trip YAML document node by node, so comments and key
order survive; sources are matched by `id`. Writes are atomic (temp file + rename) and only
happen after the merged document validates.
"""

import contextlib
import hashlib
import io
import logging
import os
import tempfile
from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic import ValidationError
from ruamel.yaml.comments import CommentedMap, CommentedSeq

from vacancy_aggregator.config.env import get_env
from vacancy_aggregator.config.loader import (
    ConfigError,
    LoadedConfig,
    format_validation_error,
    load_config,
    make_yaml,
    parse_config,
    validate_settings,
)
from vacancy_aggregator.config.models import Settings, VacancyLanguageSettings

log = logging.getLogger(__name__)


def to_plain(node: Any) -> Any:
    """CommentedMap/Seq -> plain dict/list (what the file actually contains)."""
    if isinstance(node, dict):
        return {str(k): to_plain(v) for k, v in node.items()}
    if isinstance(node, list):
        return [to_plain(v) for v in node]
    return node


def _merge_list(current: CommentedSeq, new: list[Any], key: str) -> CommentedSeq:
    """Update the sequence in place, index by index: ruamel keeps comments per index."""
    if key == "sources" and all(isinstance(i, dict) and "id" in i for i in new):
        by_id = {item.get("id"): item for item in current if isinstance(item, CommentedMap)}
        merged = []
        for item in new:
            existing = by_id.get(item["id"])
            merged.append(merge_into(existing, item) if existing is not None else item)
    else:
        merged = list(new)
    tail_comment = current.ca.items.get(len(current) - 1) if current else None
    for index, value in enumerate(merged):
        if index >= len(current):
            current.append(value)
        elif current[index] is not value and current[index] != value:
            current[index] = value  # equal scalars stay as is: quoting is preserved
    if len(current) > len(merged):
        del current[len(merged) :]
        # The comment after the old last item (e.g. before the next key) moves to the new last.
        if merged and tail_comment is not None:
            current.ca.items[len(merged) - 1] = tail_comment
    return current


def merge_into(doc: CommentedMap, data: dict[str, Any]) -> CommentedMap:
    """Make `doc` equal to `data`, reusing existing nodes to preserve comments and order."""
    for key in [k for k in doc if k not in data]:
        del doc[key]
    for key, value in data.items():
        current = doc.get(key)
        if isinstance(current, CommentedMap) and isinstance(value, dict):
            merge_into(current, value)
        elif isinstance(current, CommentedSeq) and isinstance(value, list):
            _merge_list(current, value, key)
        elif current != value or key not in doc:
            doc[key] = value
    return doc


def dump(doc: CommentedMap) -> str:
    buf = io.StringIO()
    make_yaml().dump(doc, buf)
    return buf.getvalue()


def _keep_owner(tmp: str, path: Path) -> None:
    """The api in docker runs as root: give the new file the owner of the old one, not root."""
    with contextlib.suppress(OSError):  # not root / file missing: the default owner is fine
        st = path.stat()
        if (st.st_uid, st.st_gid) != (os.getuid(), os.getgid()):
            os.chown(tmp, st.st_uid, st.st_gid)


def write_atomic(path: Path, text: str, mode: int = 0o644) -> None:
    """Temp file + rename: a reader never sees a half-written file."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.stem}.", suffix=path.suffix)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(tmp, mode)
        _keep_owner(tmp, path)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


class StaleConfigError(Exception):
    def __init__(self, path: Path) -> None:
        self.path = path
        super().__init__(f"{path} changed since it was loaded")


class ConfigStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._cache: tuple[float, LoadedConfig] | None = None

    def load(self) -> LoadedConfig:
        """Cached by mtime: cheap enough to call on every request."""
        mtime = self.path.stat().st_mtime
        if self._cache is None or self._cache[0] != mtime:
            self._cache = (mtime, load_config(self.path))
        return self._cache[1]

    @property
    def settings(self) -> Settings:
        return self.load().settings

    def raw(self) -> str:
        return self.path.read_text(encoding="utf-8")

    def version(self) -> str:
        return hashlib.sha256(self.raw().encode()).hexdigest()[:16]

    def check_version(self, expected: str | None) -> None:
        """Refuse to save over a file that changed since the client loaded it."""
        if expected is not None and expected != self.version():
            raise StaleConfigError(self.path)

    def save_document(self, data: dict[str, Any]) -> LoadedConfig:
        doc = load_config(self.path).document  # fresh copy to merge into
        merge_into(doc, data)
        try:
            validate_settings(to_plain(doc))
        except ValidationError as exc:
            raise ConfigError(self.path, format_validation_error(exc)) from exc
        return self.save_raw(dump(doc))

    def reorder_sources(self, ids: list[str]) -> LoadedConfig:
        """Put the listed sources in this order (spec §8.1); others keep their places.

        Ids missing from the file (`manual`, removed sources) are ignored. Comments travel with
        the source they are attached to (ruamel keeps them on the item's nodes).
        """
        if len(set(ids)) != len(ids):
            raise ConfigError(self.path, ["sources: повторяющиеся id в новом порядке"])
        doc = load_config(self.path).document
        seq = doc.get("sources")
        if not isinstance(seq, CommentedSeq):
            return self.load()
        rank = {sid: i for i, sid in enumerate(ids)}
        slots = [
            i for i, item in enumerate(seq) if isinstance(item, dict) and item.get("id") in rank
        ]
        moved = sorted((seq[i] for i in slots), key=lambda item: rank[item["id"]])
        for slot, item in zip(slots, moved, strict=True):
            seq[slot] = item
        return self.save_raw(dump(doc))

    def save_raw(self, text: str) -> LoadedConfig:
        loaded = parse_config(text, self.path)  # raises ConfigError, file untouched
        write_atomic(self.path, text)
        self._cache = None
        return loaded


@lru_cache
def _current_store() -> ConfigStore:
    return ConfigStore(get_env().config_path)


def current_language_settings() -> VacancyLanguageSettings:
    """`vacancy_language` of settings.yaml for the extractor (spec 030 §4.1), as the registries
    are taken; defaults when the file is missing or broken — extraction must not fail on it."""
    try:
        return _current_store().settings.vacancy_language
    except (OSError, ConfigError):
        log.warning("settings.yaml unreadable: vacancy_language defaults are used")
        return VacancyLanguageSettings()

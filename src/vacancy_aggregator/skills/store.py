"""`skills.yaml`: loading by mtime and edits from the UI (spec 007 §2, §4; plan §2).

A file with errors (edited by hand) does not replace the registry: the last valid one stays in
use and the errors are reported. Edits go into the round-trip document, so comments survive.
"""

import hashlib
from functools import lru_cache
from pathlib import Path
from typing import Any, ClassVar

from ruamel.yaml.comments import CommentedMap, CommentedSeq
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
from vacancy_aggregator.skills.registry import (
    Category,
    Registry,
    RegistryError,
    SkillEntry,
    key,
    parse_registry,
)


class SkillNotFound(KeyError):
    pass


def _node(entry: SkillEntry) -> CommentedMap:
    synonyms = CommentedSeq(entry.synonyms)
    synonyms.fa.set_flow_style()
    node = CommentedMap(name=entry.name, synonyms=synonyms)
    if entry.not_skill:
        node["not_skill"] = True
    if entry.categories:
        categories = CommentedSeq(entry.categories)
        categories.fa.set_flow_style()
        node["categories"] = categories
    return node


class RegistryStore[R, E]:
    """A YAML registry file: `{ROOT: [entries]}` plus whatever the subclass keeps beside it."""

    ROOT: ClassVar[str]
    NOT_FOUND: ClassVar[type[KeyError]]

    def __init__(self, path: Path) -> None:
        self.path = path
        self._stamp: tuple[int, int, int] | None = None  # mtime_ns, size, inode
        self._registry = self._empty()
        self._errors: list[str] = []

    def _empty(self) -> R:
        raise NotImplementedError

    def _parse_data(self, data: Any) -> R:
        """The plain document as a registry; raises RegistryError."""
        raise NotImplementedError

    def _node(self, entry: E) -> CommentedMap:
        raise NotImplementedError

    def _read(self) -> str | None:
        try:
            return self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None

    def _parse(self, text: str | None) -> tuple[CommentedMap | None, R]:
        if text is None:
            return None, self._empty()
        try:
            doc = make_yaml().load(text)
        except YAMLError as exc:
            raise RegistryError([f"невалидный YAML: {exc}"]) from exc
        if doc is not None and not isinstance(doc, CommentedMap):
            raise RegistryError([f"ожидается {self.ROOT}: [список]"])
        return doc, self._parse_data(to_plain(doc))

    def load(self) -> R:
        """The registry in use; re-read when the file changes."""
        try:
            st = self.path.stat()
            stamp: tuple[int, int, int] | None = (st.st_mtime_ns, st.st_size, st.st_ino)
        except FileNotFoundError:
            stamp = None
        if stamp != self._stamp or stamp is None:
            self._stamp = stamp
            try:
                _, self._registry = self._parse(self._read())
                self._errors = []
            except RegistryError as exc:
                self._errors = exc.errors  # the previous registry stays
        return self._registry

    @property
    def registry(self) -> R:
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

    def _edit(self, change: Any, *, whole: bool = False) -> R:
        """`change(entries_seq)`, or `change(doc)` with `whole`."""
        doc, _ = self._parse(self._read())  # the file's own errors refuse the edit
        if doc is None:
            doc = CommentedMap()
        seq = doc.get(self.ROOT)
        if not isinstance(seq, CommentedSeq):
            seq = doc[self.ROOT] = CommentedSeq()
        change(doc if whole else seq)
        registry = self._parse_data(to_plain(doc))  # raises: the file stays as it was
        write_atomic(self.path, dump(doc))
        self._stamp, self._registry, self._errors = None, registry, []
        return registry

    def _index(self, seq: CommentedSeq, name: str) -> int:
        for i, item in enumerate(seq):
            if isinstance(item, dict) and key(str(item.get("name", ""))) == key(name):
                return i
        raise self.NOT_FOUND(name)

    def add(self, entry: E) -> R:
        return self._edit(lambda seq: seq.append(self._node(entry)))

    def update(self, name: str, entry: E) -> R:
        def change(seq: CommentedSeq) -> None:
            i = self._index(seq, name)
            if isinstance(seq[i], CommentedMap):
                node = self._node(entry)
                merge_into(seq[i], to_plain(node))
                for k, v in node.items():  # a new list key keeps the flow style
                    if isinstance(v, CommentedSeq) and not isinstance(seq[i].get(k), CommentedSeq):
                        seq[i][k] = v
            else:
                seq[i] = self._node(entry)

        return self._edit(change)

    def delete(self, name: str) -> R:
        return self._edit(lambda seq: seq.pop(self._index(seq, name)))


class SkillStore(RegistryStore[Registry, SkillEntry]):
    ROOT = "skills"
    NOT_FOUND = SkillNotFound

    def _empty(self) -> Registry:
        return Registry.empty()

    def _parse_data(self, data: Any) -> Registry:
        return parse_registry(data)

    def _node(self, entry: SkillEntry) -> CommentedMap:
        return _node(entry)

    def set_categories(
        self, categories: list[Category], renames: dict[str, str | None] | None = None
    ) -> Registry:
        """The whole category list (order, English names); `renames` {old: new | None} renames
        or removes the category in the skills' `categories` (spec 007 §4)."""
        renames = {key(old): new for old, new in (renames or {}).items()}

        def change(doc: CommentedMap) -> None:
            seq = CommentedSeq(CommentedMap(c.as_dict()) for c in categories)
            if "categories" in doc:
                doc["categories"] = seq
            else:
                doc.insert(0, "categories", seq)  # before the (long) skills list
            for item in doc["skills"]:
                own = item.get("categories") if isinstance(item, dict) else None
                if not isinstance(own, list) or not any(key(str(c)) in renames for c in own):
                    continue
                new = [renames.get(key(str(c)), c) for c in own]
                new = list(dict.fromkeys(c for c in new if c))
                if new:
                    item["categories"] = CommentedSeq(new)
                    item["categories"].fa.set_flow_style()
                else:
                    del item["categories"]

        return self._edit(change, whole=True)


@lru_cache
def get_skill_store() -> SkillStore:
    return SkillStore(get_env().skills_path)


def current_registry() -> Registry:
    return get_skill_store().registry

"""`skills.yaml`: loading by mtime and edits from the UI (spec 007 §2, §4; plan §2).

A file with errors (edited by hand) does not replace the registry: the last valid one stays in
use and the errors are reported. Edits go into the round-trip document, so comments survive.
"""

import hashlib
from functools import lru_cache
from pathlib import Path
from typing import Any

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


class SkillStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._stamp: tuple[int, int, int] | None = None  # mtime_ns, size, inode
        self._registry = Registry.empty()
        self._errors: list[str] = []

    def _read(self) -> str | None:
        try:
            return self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None

    def _parse(self, text: str | None) -> tuple[CommentedMap | None, Registry]:
        if text is None:
            return None, Registry.empty()
        try:
            doc = make_yaml().load(text)
        except YAMLError as exc:
            raise RegistryError([f"невалидный YAML: {exc}"]) from exc
        if doc is not None and not isinstance(doc, CommentedMap):
            raise RegistryError(["ожидается skills: [список навыков]"])
        return doc, parse_registry(to_plain(doc))

    def load(self) -> Registry:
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
    def registry(self) -> Registry:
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

    def _edit(self, change: Any, *, whole: bool = False) -> Registry:
        """`change(skills_seq)`, or `change(doc)` with `whole`."""
        doc, _ = self._parse(self._read())  # the file's own errors refuse the edit
        if doc is None:
            doc = CommentedMap()
        seq = doc.get("skills")
        if not isinstance(seq, CommentedSeq):
            seq = doc["skills"] = CommentedSeq()
        change(doc if whole else seq)
        registry = parse_registry(to_plain(doc))  # raises: the file stays as it was
        write_atomic(self.path, dump(doc))
        self._stamp, self._registry, self._errors = None, registry, []
        return registry

    @staticmethod
    def _index(seq: CommentedSeq, name: str) -> int:
        for i, item in enumerate(seq):
            if isinstance(item, dict) and key(str(item.get("name", ""))) == key(name):
                return i
        raise SkillNotFound(name)

    def add(self, entry: SkillEntry) -> Registry:
        return self._edit(lambda seq: seq.append(_node(entry)))

    def update(self, name: str, entry: SkillEntry) -> Registry:
        def change(seq: CommentedSeq) -> None:
            i = self._index(seq, name)
            if isinstance(seq[i], CommentedMap):
                merge_into(seq[i], to_plain(_node(entry)))
                if not isinstance(seq[i].get("categories", CommentedSeq()), CommentedSeq):
                    seq[i]["categories"] = _node(entry)["categories"]  # a new key: flow style
            else:
                seq[i] = _node(entry)

        return self._edit(change)

    def delete(self, name: str) -> Registry:
        return self._edit(lambda seq: seq.pop(self._index(seq, name)))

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

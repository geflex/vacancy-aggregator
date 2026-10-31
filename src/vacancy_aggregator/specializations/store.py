"""`specializations.yaml`: loading by mtime and edits from the UI (spec 013 §2, §4.2)."""

from functools import lru_cache
from typing import Any

from ruamel.yaml.comments import CommentedMap, CommentedSeq

from vacancy_aggregator.config.env import get_env
from vacancy_aggregator.skills.store import RegistryStore
from vacancy_aggregator.specializations.registry import (
    SpecializationEntry,
    SpecializationRegistry,
    parse_specializations,
)


class SpecializationNotFound(KeyError):
    pass


def _flow(items: tuple[str, ...]) -> CommentedSeq:
    seq = CommentedSeq(items)
    seq.fa.set_flow_style()
    return seq


class SpecializationStore(RegistryStore[SpecializationRegistry, SpecializationEntry]):
    ROOT = "specializations"
    NOT_FOUND = SpecializationNotFound

    def _empty(self) -> SpecializationRegistry:
        return SpecializationRegistry.empty()

    def _parse_data(self, data: Any) -> SpecializationRegistry:
        return parse_specializations(data)

    def _node(self, entry: SpecializationEntry) -> CommentedMap:
        node = CommentedMap(name=entry.name, synonyms=_flow(entry.synonyms))
        if entry.fallback:
            node["fallback"] = _flow(entry.fallback)
        return node


@lru_cache
def get_specialization_store() -> SpecializationStore:
    return SpecializationStore(get_env().specializations_path)


def current_specializations() -> SpecializationRegistry:
    return get_specialization_store().registry

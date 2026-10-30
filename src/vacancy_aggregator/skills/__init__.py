"""The skills registry (spec 007): `skills.yaml`, matching skills in text, normalizing names."""

from vacancy_aggregator.skills.registry import (
    NOT_SKILL,
    Category,
    Registry,
    RegistryError,
    SkillEntry,
)
from vacancy_aggregator.skills.store import SkillStore, current_registry, get_skill_store

__all__ = [
    "NOT_SKILL",
    "Category",
    "Registry",
    "RegistryError",
    "SkillEntry",
    "SkillStore",
    "current_registry",
    "get_skill_store",
]

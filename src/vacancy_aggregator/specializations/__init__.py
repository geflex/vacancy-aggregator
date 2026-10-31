"""The specializations registry (spec 012): `specializations.yaml`, matching vacancy titles."""

from vacancy_aggregator.specializations.registry import (
    SpecializationEntry,
    SpecializationRegistry,
    parse_specializations,
)
from vacancy_aggregator.specializations.store import (
    SpecializationNotFound,
    SpecializationStore,
    current_specializations,
    get_specialization_store,
)

__all__ = [
    "SpecializationEntry",
    "SpecializationNotFound",
    "SpecializationRegistry",
    "SpecializationStore",
    "current_specializations",
    "get_specialization_store",
    "parse_specializations",
]

"""Selection hints are independent of resume content (061)."""

from dataclasses import dataclass
from typing import Any

from vacancy_aggregator.db.models import CvDocument, CvFile, CvSnapshot, CvVariant

from .errors import CvError


@dataclass(frozen=True)
class SpecializationChange:
    values: list[str]
    registry_names: list[str]

    def apply(self, item: CvVariant | CvSnapshot | CvDocument | CvFile) -> None:
        # Existing names can outlive the registry entry. They may be kept or removed.
        allowed = set(self.registry_names) | set(item.specializations)
        for value in self.values:
            if value not in allowed:
                raise CvError(422, f"Нет в реестре специализаций: {value}")
        item.specializations = self.values


def archived_specializations(row: dict[str, Any]) -> list[str]:
    values = row.get("specializations", [])
    if not isinstance(values, list) or not all(isinstance(v, str) and v.strip() for v in values):
        raise CvError(422, "Некорректные специализации резюме в архиве")
    return list(dict.fromkeys(values))

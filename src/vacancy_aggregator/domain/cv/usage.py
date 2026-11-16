"""Where the profile's achievements, wordings and positions are shown (spec 031 §8.1)."""

from datetime import date

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.cv.resolve import resolve
from vacancy_aggregator.skills.registry import Registry

from .variants import Bases


class UsedIn(BaseModel):
    id: int
    name: str


class AchievementUsage(BaseModel):
    variants: list[UsedIn] = []  # where the achievement is shown
    wordings: dict[str, list[UsedIn]] = {}  # `main`, a wording's id or `own` → where with it


class ProfileUsage(BaseModel):
    achievements: dict[str, AchievementUsage] = {}  # by achievement id
    positions: dict[str, dict[str, list[UsedIn]]] = {}  # company id → position id or `own` → …


async def profile_usage(
    session: AsyncSession, registry: Registry, today: date | None = None
) -> ProfileUsage:
    """By the resolved resumes of every variant on the current profile: a pinned one is built on
    an old version and is not counted (spec 031 §8.1)."""
    today = today or date.today()
    out = ProfileUsage()
    bases = await Bases(session).load()
    for variant in sorted(bases.by_id.values(), key=lambda v: v.name.casefold()):
        base = await bases.of(variant)
        if base.version is not None:
            continue
        resolution = resolve(base.profile, base.merged, registry, today)
        used = UsedIn(id=variant.id, name=variant.name)
        for ref, choice in resolution.choices.items():
            parts = ref.split(".")
            if len(parts) == 3 and parts[2] == "position":
                out.positions.setdefault(parts[1], {}).setdefault(choice, []).append(used)
            elif len(parts) == 4 and parts[2] == "achievements":
                usage = out.achievements.setdefault(parts[3], AchievementUsage())
                usage.variants.append(used)
                usage.wordings.setdefault(choice, []).append(used)
    return out

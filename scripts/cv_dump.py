"""Итоговые резюме всех вариантов на обоих языках — в JSON (полная сверка перехода, спека 031 §5.3).

Запуск кодом любой ветки против базы из `DATABASE_URL`:

    DATABASE_URL=postgresql+asyncpg://va:va@127.0.0.1:5434/<база> \\
        uv run python <путь>/cv_dump.py out.json

Скрипт опирается только на то, что есть и до, и после спеки 031 (`Bases`, `resolve`, `merge`).
Поля `level` и `grade` итогового резюме (их нет после 031) не выгружаются.
"""

import asyncio
import json
import sys
from datetime import date
from typing import Any

from vacancy_aggregator.cv.model import merge
from vacancy_aggregator.cv.resolve import resolve
from vacancy_aggregator.db.session import get_sessionmaker
from vacancy_aggregator.domain.cv.variants import Bases
from vacancy_aggregator.skills import get_skill_store


async def dump() -> dict[str, Any]:
    registry = get_skill_store().load()
    today = date.today()
    out: dict[str, Any] = {}
    async with get_sessionmaker()() as session:
        bases = await Bases(session).load()
        for variant in sorted(bases.by_id.values(), key=lambda v: v.id):
            base = await bases.of(variant)
            for lang in ("ru", "en"):
                merged = merge(base.merged, {"lang": lang})
                resolution = resolve(base.profile, merged, registry, today)
                cv = resolution.cv.model_dump(mode="json")
                cv.pop("level", None)
                cv.pop("grade", None)
                out[f"{variant.id} {variant.name} [{lang}]"] = {
                    "cv": cv,
                    "issues": sorted(
                        f"{i.severity} {i.ref} {i.message}" for i in resolution.issues
                    ),
                    "included": sorted(k for k, s in resolution.elements.items() if s.included),
                }
    return out


def main() -> None:
    data = asyncio.run(dump())
    path = sys.argv[1] if len(sys.argv) > 1 else "-"
    text = json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True)
    if path == "-":
        print(text)
    else:
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)


if __name__ == "__main__":
    main()

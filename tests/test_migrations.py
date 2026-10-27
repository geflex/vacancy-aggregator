"""Data migrations on a temporary database: upgrade to the revision before, seed, upgrade."""

import asyncio
import json

import asyncpg
import pytest
from alembic import command
from sqlalchemy.engine import make_url

from vacancy_aggregator.cli import alembic_config

pytestmark = pytest.mark.db


def _alembic(url: str):
    cfg = alembic_config()
    cfg.set_main_option("sqlalchemy.url", url)
    return cfg


def _dsn(url: str) -> str:
    return make_url(url).set(drivername="postgresql").render_as_string(hide_password=False)


async def _execute(url: str, *statements: str) -> None:
    conn = await asyncpg.connect(_dsn(url))
    try:
        for sql in statements:
            await conn.execute(sql)
    finally:
        await conn.close()


async def _metadata(url: str) -> dict[str, tuple[dict, dict, dict]]:
    conn = await asyncpg.connect(_dsn(url))
    try:
        rows = await conn.fetch(
            "SELECT external_id, source_metadata, manual_metadata, metadata_origin FROM vacancies"
        )
    finally:
        await conn.close()
    return {r[0]: tuple(json.loads(r[i]) for i in (1, 2, 3)) for r in rows}


def _vacancy(external_id: str, source: dict, manual: dict, origin: dict) -> str:
    return (
        "INSERT INTO vacancies (source_id, external_id, title, source_metadata, manual_metadata,"
        f" metadata_origin) VALUES ('s', '{external_id}', 't', '{json.dumps(source)}',"
        f" '{json.dumps(manual)}', '{json.dumps(origin)}')"
    )


def test_0003_experience_min_and_skill_objects(temporary_database) -> None:
    with temporary_database() as url:
        cfg = _alembic(url)
        command.upgrade(cfg, "0002")
        asyncio.run(
            _execute(
                url,
                "INSERT INTO sources (id, platform, name) VALUES ('s', 'hh', 's')",
                _vacancy(
                    "1",
                    {"experience": "3-6", "skills": ["Python", "SQL"], "company": "A"},
                    {"experience": None, "skills": ["Go"]},
                    {"experience": "platform", "skills": "platform"},
                ),
                _vacancy("2", {"experience": "senior"}, {"experience": "5+"}, {}),
                _vacancy("3", {}, {}, {}),
            )
        )
        command.upgrade(cfg, "0003")
        md = asyncio.run(_metadata(url))
        assert md["1"] == (
            {"experience_min": 3, "skills": [{"name": "Python"}, {"name": "SQL"}], "company": "A"},
            {"experience_min": None, "skills": [{"name": "Go"}]},
            {"experience_min": "platform", "skills": "platform"},
        )
        # Not a number: kept as the extra field `experience`.
        assert md["2"] == ({"experience": "senior"}, {"experience_min": 5}, {})
        assert md["3"] == ({}, {}, {})

        command.downgrade(cfg, "0002")
        md = asyncio.run(_metadata(url))
        assert md["1"][0] == {"experience": "3+", "skills": ["Python", "SQL"], "company": "A"}
        assert md["1"][1] == {"experience": None, "skills": ["Go"]}


def test_0006_groups_share_priority_notes_hidden(temporary_database) -> None:
    with temporary_database() as url:
        cfg = _alembic(url)
        command.upgrade(cfg, "0005")

        def row(id_: int, group: str, priority: str, hidden: str, notes: str) -> str:
            return (
                "INSERT INTO vacancies (id, source_id, external_id, title, group_id, priority,"
                f" hidden, notes) VALUES ({id_}, 's', '{id_}', 't', {group}, {priority},"
                f" {hidden}, '{notes}')"
            )

        asyncio.run(
            _execute(
                url,
                "INSERT INTO sources (id, platform, name) VALUES ('s', 'hh', 's')",
                "INSERT INTO vacancy_groups (id, canonical_vacancy_id) VALUES (1, NULL)",
                row(1, "1", "1", "false", "first"),
                row(2, "1", "NULL", "true", " canonical "),
                row(3, "1", "3", "false", "first"),
                row(4, "NULL", "5", "false", "alone"),
                "UPDATE vacancy_groups SET canonical_vacancy_id = 2",
            )
        )
        command.upgrade(cfg, "0006")

        async def fetch():
            conn = await asyncpg.connect(_dsn(url))
            try:
                return await conn.fetch("SELECT id, priority, hidden, notes FROM vacancies")
            finally:
                await conn.close()

        rows = {r["id"]: tuple(r)[1:] for r in asyncio.run(fetch())}
        shared = (3, True, "canonical\n\n---\n\nfirst")
        assert rows == {1: shared, 2: shared, 3: shared, 4: (5, False, "alone")}


async def test_models_match_migrations(engine) -> None:
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext

    from vacancy_aggregator.db.models import Base

    async with engine.connect() as conn:
        diff = await conn.run_sync(
            lambda sync: compare_metadata(MigrationContext.configure(sync), Base.metadata)
        )
    assert diff == []

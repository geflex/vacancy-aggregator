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


def test_0009_positions(temporary_database) -> None:
    with temporary_database() as url:
        cfg = _alembic(url)
        command.upgrade(cfg, "0008")

        def row(id_: int, group: str, priority: str, hidden: str, notes: str, md: dict) -> str:
            return (
                "INSERT INTO vacancies (id, source_id, external_id, title, group_id, priority,"
                f" hidden, notes, source_metadata, metadata_origin) VALUES ({id_}, 's', '{id_}',"
                f" 't', {group}, {priority}, {hidden}, '{notes}', '{json.dumps(md)}',"
                f" '{json.dumps(dict.fromkeys(md, 'extracted'))}')"
            )

        asyncio.run(
            _execute(
                url,
                "INSERT INTO sources (id, platform, name) VALUES ('s', 'hh', 's')",
                "INSERT INTO vacancy_groups (id, canonical_vacancy_id) VALUES (1, NULL)",
                row(1, "1", "4", "true", "shared", {"company": "A"}),
                row(2, "1", "4", "true", "shared", {"tags": ["x"]}),
                row(3, "NULL", "2", "false", "alone", {"company": "B", "tags": []}),
                "UPDATE vacancy_groups SET canonical_vacancy_id = 2",
                "SELECT setval('vacancy_groups_id_seq', 1)",
            )
        )
        command.upgrade(cfg, "0009")

        async def fetch():
            conn = await asyncpg.connect(_dsn(url))
            try:
                return await conn.fetch(
                    "SELECT v.id, g.id AS g, g.canonical_vacancy_id AS c, g.priority, g.hidden,"
                    " g.notes, g.metadata, g.confirmed_metadata, g.merged_stale FROM vacancies v"
                    " JOIN vacancy_groups g ON g.id = v.group_id ORDER BY v.id"
                )
            finally:
                await conn.close()

        rows = {r["id"]: r for r in asyncio.run(fetch())}
        assert rows[1]["g"] == rows[2]["g"] == 1 and rows[3]["g"] != 1
        assert tuple(rows[1])[2:6] == (2, 4, True, "shared")
        assert tuple(rows[3])[2:6] == (3, 2, False, "alone")
        assert json.loads(rows[3]["metadata"]) == {"company": "B", "tags": []}
        assert json.loads(rows[3]["confirmed_metadata"]) == {}  # extracted: not confirmed
        assert all(r["merged_stale"] for r in rows.values())  # recomputed by `maintain`

        command.downgrade(cfg, "0008")

        async def fetch_old():
            conn = await asyncpg.connect(_dsn(url))
            try:
                return await conn.fetch(
                    "SELECT id, group_id, priority, hidden, notes FROM vacancies ORDER BY id"
                )
            finally:
                await conn.close()

        assert [tuple(r) for r in asyncio.run(fetch_old())] == [
            (1, 1, 4, True, "shared"),
            (2, 1, 4, True, "shared"),
            (3, None, 2, False, "alone"),
        ]


def test_0049_user_llm_context(temporary_database) -> None:
    """Spec 053 §5: the table appears and goes away with the revision."""

    async def exists(url: str) -> bool:
        conn = await asyncpg.connect(_dsn(url))
        try:
            return bool(
                await conn.fetchval("SELECT to_regclass('public.user_llm_context') IS NOT NULL")
            )
        finally:
            await conn.close()

    with temporary_database() as url:
        cfg = _alembic(url)
        command.upgrade(cfg, "head")
        assert asyncio.run(exists(url))
        asyncio.run(_execute(url, "INSERT INTO user_llm_context (id) VALUES (1)"))
        command.downgrade(cfg, "83d4788fbdf1")
        assert not asyncio.run(exists(url))
        command.upgrade(cfg, "head")
        assert asyncio.run(exists(url))


async def test_models_match_migrations(engine) -> None:
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext

    from vacancy_aggregator.db.models import Base

    async with engine.connect() as conn:
        diff = await conn.run_sync(
            lambda sync: compare_metadata(MigrationContext.configure(sync), Base.metadata)
        )
    assert diff == []


def test_0054_existing_vacancies_are_complete(temporary_database) -> None:
    async def read_card(url):
        conn = await asyncpg.connect(_dsn(url))
        try:
            return await conn.fetchrow(
                "SELECT title, partially_fetched, error FROM vacancies WHERE external_id = '42'"
            )
        finally:
            await conn.close()

    with temporary_database() as url:
        cfg = _alembic(url)
        command.upgrade(cfg, "44bfe063e34b")
        asyncio.run(
            _execute(
                url,
                "INSERT INTO sources (id, platform, name) VALUES ('s', 'hh', 's')",
                "INSERT INTO vacancy_groups DEFAULT VALUES",
                "INSERT INTO vacancies (source_id, external_id, title, group_id)"
                " VALUES ('s', '42', 'Python', currval('vacancy_groups_id_seq'))",
            )
        )
        command.upgrade(cfg, "0054")
        assert tuple(asyncio.run(read_card(url))) == ("Python", False, None)


def test_0055_creation_method(temporary_database) -> None:
    async def read_methods(url):
        conn = await asyncpg.connect(_dsn(url))
        try:
            return dict(await conn.fetch("SELECT external_id, creation_method FROM vacancies"))
        finally:
            await conn.close()

    with temporary_database() as url:
        cfg = _alembic(url)
        command.upgrade(cfg, "0054")
        asyncio.run(
            _execute(
                url,
                "INSERT INTO sources (id, platform, name) VALUES "
                "('manual', 'manual', 'Вручную'), ('s', 'hh', 's')",
                "INSERT INTO vacancy_groups DEFAULT VALUES",
                """INSERT INTO vacancies (source_id, external_id, title, group_id, url, raw)
                   VALUES ('manual', '1', 'a', 1, 'https://example.org', NULL),
                          ('manual', '2', 'b', 1, NULL, '{"by_link":{"link":"url"}}'),
                          ('s', '3', 'c', 1, NULL, NULL)""",
            )
        )
        command.upgrade(cfg, "0055")
        assert asyncio.run(read_methods(url)) == {"1": "manual", "2": "by_link", "3": "collected"}


def test_0056_cv_purpose(temporary_database) -> None:
    async def check(url):
        conn = await asyncpg.connect(_dsn(url))
        try:
            rows = await conn.fetch("""
                SELECT name, note, specializations FROM cv_variants
                UNION ALL SELECT name, note, specializations FROM cv_snapshots
                UNION ALL SELECT name, note, specializations FROM cv_documents
                UNION ALL SELECT name, note, specializations FROM cv_files
            """)
            assert {r["name"]: r["note"] for r in rows} == {
                "variant": "",
                "snapshot": "",
                "document": "old note",
                "file": "old file note",
            }
            assert all(json.loads(r["specializations"]) == [] for r in rows)
        finally:
            await conn.close()

    with temporary_database() as url:
        cfg = _alembic(url)
        command.upgrade(cfg, "0055")
        asyncio.run(
            _execute(
                url,
                "INSERT INTO cv_variants (name) VALUES ('variant')",
                "INSERT INTO cv_snapshots (name,pdf_name,pdf_path,pdf_size) "
                "VALUES ('snapshot','s','s',1)",
                "INSERT INTO cv_documents (name,body,initial_body,note) "
                "VALUES ('document','','','old note')",
                """INSERT INTO cv_files (name,filename,content_type,size,path,sha256,origin,note)
               VALUES ('file','f','text/plain',1,'f','abc','upload','old file note')""",
            )
        )
        command.upgrade(cfg, "0056")
        asyncio.run(check(url))
        command.downgrade(cfg, "0055")
        command.upgrade(cfg, "0056")
        asyncio.run(check(url))

"""Backups before migrations (spec 019)."""

import asyncio
import os
import shutil
import stat
from pathlib import Path

import asyncpg
import pytest
from alembic import command
from alembic.script import ScriptDirectory
from sqlalchemy.engine import make_url
from typer.testing import CliRunner

from vacancy_aggregator.cli import alembic_config, app, migration_steps
from vacancy_aggregator.config import get_env
from vacancy_aggregator.db.backup import (
    BackupError,
    StartupBackup,
    dump,
    list_backups,
    prune,
    restore,
)

needs_pg_tools = pytest.mark.skipif(
    shutil.which("pg_dump") is None or shutil.which("pg_restore") is None,
    reason="pg_dump/pg_restore are not installed",
)


def _touch(directory: Path, *names: str) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    for name in names:
        (directory / name).write_bytes(b"x")


def _broken_pg_dump(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A `pg_dump` that fails, first on PATH."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake = bin_dir / "pg_dump"
    fake.write_text("#!/bin/sh\necho 'server version mismatch' >&2\nexit 1\n")
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")


# --- pure ---------------------------------------------------------------------------------------


def test_prune_keeps_newest_automatic_and_every_manual(tmp_path: Path) -> None:
    auto = [f"va-20261101-0000{i:02d}-alembic-0001-0002.dump" for i in range(8)]
    auto += [f"va-20261102-0000{i:02d}-startup.dump" for i in range(4)]
    manual = ["va-20261001-000000-manual.dump", "va-20261001-000001-pre-restore.dump"]
    _touch(tmp_path, *auto, *manual, "notes.txt", "va-20261103-000000-startup.dump.partial")

    removed = prune(tmp_path, keep=10)

    assert sorted(p.name for p in removed) == sorted(auto[:2])
    left = {p.name for p in tmp_path.iterdir()}
    assert set(manual) <= left and set(auto[2:]) <= left and "notes.txt" in left


def test_list_backups_reads_names(tmp_path: Path) -> None:
    _touch(tmp_path, "va-20261104-203100-startup.dump", "va-20261104-203100-x.dump.partial")
    [item] = list_backups(tmp_path)
    assert item.reason == "startup" and item.created.hour == 20 and item.size == 1
    assert list_backups(tmp_path / "missing") == []


def test_migration_steps() -> None:
    script = ScriptDirectory.from_config(alembic_config())
    head = script.get_current_head()
    assert head is not None
    previous = script.get_revision(head).down_revision
    assert isinstance(previous, str)

    assert migration_steps(script, (previous,), "head", up=True) == [head]
    assert migration_steps(script, (head,), "head", up=True) == []
    assert migration_steps(script, (head,), previous, up=False) == [head]
    assert migration_steps(script, (head,), head, up=False) == []
    assert migration_steps(script, (head,), "no-such-revision", up=True) is None


def test_failed_pg_dump_leaves_no_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _broken_pg_dump(tmp_path, monkeypatch)
    with pytest.raises(BackupError, match="server version mismatch"):
        dump("postgresql+asyncpg://va:va@127.0.0.1:1/va", tmp_path / "backups", "startup")
    assert list((tmp_path / "backups").iterdir()) == []


def test_missing_pg_dump(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(BackupError, match="pg_dump"):
        dump("postgresql+asyncpg://va:va@127.0.0.1:1/va", tmp_path / "backups", "manual")


async def test_startup_backup_once_and_off(tmp_path: Path, monkeypatch) -> None:
    calls: list[str] = []
    monkeypatch.setattr(
        "vacancy_aggregator.db.backup.dump",
        lambda url, directory, reason: calls.append(reason) or directory / "x.dump",
    )
    on = StartupBackup("postgresql://x/va", tmp_path, enabled=True)
    await on.ensure()
    await on.ensure()
    await StartupBackup("postgresql://x/va", tmp_path, enabled=False).ensure()
    assert calls == ["startup"]


# --- with a database ------------------------------------------------------------------------------


async def _fetch(url: str, sql: str):
    dsn = make_url(url).set(drivername="postgresql").render_as_string(hide_password=False)
    conn = await asyncpg.connect(dsn)
    try:
        return await conn.fetchval(sql)
    finally:
        await conn.close()


async def _execute(url: str, sql: str) -> None:
    dsn = make_url(url).set(drivername="postgresql").render_as_string(hide_password=False)
    conn = await asyncpg.connect(dsn)
    try:
        await conn.execute(sql)
    finally:
        await conn.close()


def _upgrade(url: str, revision: str) -> None:
    cfg = alembic_config()
    cfg.set_main_option("sqlalchemy.url", url)
    command.upgrade(cfg, revision)


@pytest.fixture
def cli_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """`va` against a given database, with backups on and the data dir in `tmp_path`."""

    def use(url: str) -> Path:
        monkeypatch.setenv("DATABASE_URL", url)
        monkeypatch.setenv("VA_DATA_DIR", str(tmp_path / "data"))
        monkeypatch.setenv("VA_DB_BACKUP", "1")
        get_env.cache_clear()
        return tmp_path / "data" / "backups"

    yield use
    get_env.cache_clear()


@pytest.mark.db
@needs_pg_tools
def test_upgrade_backs_up_only_when_there_is_something_to_apply(
    temporary_database, cli_env
) -> None:
    script = ScriptDirectory.from_config(alembic_config())
    head = script.get_current_head()
    assert head is not None
    previous = script.get_revision(head).down_revision
    with temporary_database() as url:
        _upgrade(url, str(previous))
        backups = cli_env(url)

        result = CliRunner().invoke(app, ["db", "upgrade"])
        assert result.exit_code == 0, result.output
        [item] = list_backups(backups)
        assert item.reason == f"alembic-{previous}-{head}"

        result = CliRunner().invoke(app, ["db", "upgrade"])  # already at head: no backup
        assert result.exit_code == 0, result.output
        assert len(list_backups(backups)) == 1


@pytest.mark.db
def test_no_backup_no_upgrade(temporary_database, cli_env, tmp_path, monkeypatch) -> None:
    script = ScriptDirectory.from_config(alembic_config())
    head = script.get_current_head()
    assert head is not None
    previous = script.get_revision(head).down_revision
    with temporary_database() as url:
        _upgrade(url, str(previous))
        cli_env(url)
        _broken_pg_dump(tmp_path, monkeypatch)

        result = CliRunner().invoke(app, ["db", "upgrade"])

        assert result.exit_code == 1
        assert "migration not applied" in result.output
        assert asyncio.run(_fetch(url, "SELECT version_num FROM alembic_version")) == previous


@pytest.mark.db
@needs_pg_tools
def test_dump_and_restore(temporary_database, tmp_path: Path) -> None:
    with temporary_database() as url:
        _upgrade(url, "head")
        asyncio.run(
            _execute(url, "INSERT INTO cv_profile (id, document, version) VALUES (1, '{}', 7)")
        )
        path = dump(url, tmp_path, "manual")
        asyncio.run(_execute(url, "UPDATE cv_profile SET version = 8"))
        asyncio.run(_execute(url, "CREATE TABLE extra (id int)"))  # made after the backup

        restore(url, path)

        assert asyncio.run(_fetch(url, "SELECT version FROM cv_profile")) == 7
        assert asyncio.run(_fetch(url, "SELECT to_regclass('extra')")) is None


@pytest.mark.db
def test_restore_refuses_while_connected(temporary_database, cli_env, tmp_path: Path) -> None:
    with temporary_database() as url:
        cli_env(url)
        file = tmp_path / "x.dump"
        file.write_bytes(b"x")

        async def hold() -> int:
            dsn = make_url(url).set(drivername="postgresql").render_as_string(hide_password=False)
            conn = await asyncpg.connect(dsn)
            try:
                return await asyncio.to_thread(
                    lambda: CliRunner().invoke(app, ["db", "restore", str(file), "--yes"]).exit_code
                )
            finally:
                await conn.close()

        assert asyncio.run(hold()) == 1


LEGACY = {"name": {"ru": "И"}, "hidden_skills": ["PostgreSQL"]}  # before spec 018


async def _legacy_profile(db) -> None:
    from vacancy_aggregator.db.models import CvProfile

    async with db.begin() as s:
        s.add(CvProfile(id=1, document=LEGACY, version=1))


class _Counting:
    def __init__(self, error: Exception | None = None) -> None:
        self.calls = 0
        self.error = error

    async def ensure(self) -> None:
        self.calls += 1
        if self.error:
            raise self.error


@pytest.mark.db
async def test_startup_migrations_back_up_only_changes(db) -> None:
    from vacancy_aggregator.api.app import startup_migrations

    await _legacy_profile(db)
    backup = _Counting()
    await startup_migrations(db, backup)  # type: ignore[arg-type]
    assert backup.calls == 1
    again = _Counting()
    await startup_migrations(db, again)  # type: ignore[arg-type]
    assert again.calls == 0


@pytest.mark.db
async def test_startup_migrations_stop_without_backup(db) -> None:
    from vacancy_aggregator.api.app import startup_migrations
    from vacancy_aggregator.db.models import CvProfile

    await _legacy_profile(db)
    with pytest.raises(BackupError):
        await startup_migrations(db, _Counting(BackupError("no pg_dump")))  # type: ignore[arg-type]
    async with db.begin() as s:
        row = await s.get(CvProfile, 1)
        assert row is not None and row.document == LEGACY


@pytest.mark.db
@needs_pg_tools
async def test_startup_backup_holds_the_state_before(
    db, database_url, temporary_database, tmp_path
):
    """pg_dump runs beside the open transaction and sees the database before the migration."""
    from vacancy_aggregator.api.app import startup_migrations

    await _legacy_profile(db)
    backup = StartupBackup(database_url, tmp_path, enabled=True)
    await startup_migrations(db, backup)
    assert backup.path is not None and backup.path.name.endswith("-startup.dump")
    path = backup.path

    def restored() -> str:  # the fixture runs its own event loop: in a thread
        with temporary_database() as copy:
            restore(copy, path)
            return asyncio.run(_fetch(copy, "SELECT document::text FROM cv_profile"))

    document = await asyncio.to_thread(restored)
    assert "hidden_skills" in document and "skill_categories" not in document

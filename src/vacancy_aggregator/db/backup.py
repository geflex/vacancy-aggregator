"""Database backups before migrations (spec 019): `pg_dump -Fc` into `VA_DATA_DIR/backups/`."""

import asyncio
import logging
import os
import re
import subprocess
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.ext.asyncio import create_async_engine

log = logging.getLogger(__name__)

KEEP = 10  # automatic backups kept (spec 019 §3)
MANUAL = "manual"
PRE_RESTORE = "pre-restore"
STARTUP = "startup"
_NAME = re.compile(r"^va-(\d{8}-\d{6})-(.+)\.dump$")


class BackupError(Exception):
    """A backup (or a restore) could not be made; the migration must not run."""


@dataclass(frozen=True)
class Backup:
    path: Path
    reason: str
    size: int
    created: datetime


def backups_dir(data_dir: Path) -> Path:
    return data_dir / "backups"


def is_automatic(reason: str) -> bool:
    return reason == STARTUP or reason.startswith("alembic-")


def _libpq(database_url: str) -> tuple[str, dict[str, str]]:
    """The URL for pg_dump/pg_restore (no driver, no password) and the environment with it."""
    url = make_url(database_url).set(drivername="postgresql")
    env = dict(os.environ)
    if url.password is not None:
        env["PGPASSWORD"] = str(url.password)
    return url.set(password=None).render_as_string(hide_password=False), env


def _run(args: list[str], env: dict[str, str]) -> None:
    try:
        result = subprocess.run(args, env=env, capture_output=True, text=True, check=False)
    except OSError as exc:  # no such binary
        raise BackupError(f"{args[0]}: {exc}") from exc
    if result.returncode != 0:
        raise BackupError(f"{args[0]} exited with {result.returncode}: {result.stderr.strip()}")


def dump(database_url: str, directory: Path, reason: str, *, keep: int = KEEP) -> Path:
    """The whole database into `directory/va-<time>-<reason>.dump`; older automatic backups past
    `keep` are removed after a successful automatic one."""
    try:
        directory.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise BackupError(f"{directory}: {exc}") from exc
    name = f"va-{datetime.now():%Y%m%d-%H%M%S}-{reason}.dump"
    target = directory / name
    partial = target.with_name(name + ".partial")
    url, env = _libpq(database_url)
    try:
        _run(["pg_dump", "-Fc", "--file", str(partial), "--dbname", url], env)
        partial.rename(target)
    except OSError as exc:
        raise BackupError(f"{target}: {exc}") from exc
    finally:
        partial.unlink(missing_ok=True)
    log.info("database backup: %s", target)
    if is_automatic(reason):
        prune(directory, keep)
    return target


def list_backups(directory: Path) -> list[Backup]:
    """Backups in `directory`, oldest first."""
    if not directory.is_dir():
        return []
    out = []
    for path in sorted(directory.iterdir()):
        if path.is_file() and (m := _NAME.match(path.name)):
            created = datetime.strptime(m[1], "%Y%m%d-%H%M%S")
            out.append(Backup(path, m[2], path.stat().st_size, created))
    return out


def prune(directory: Path, keep: int = KEEP) -> list[Path]:
    """Removes automatic backups past the newest `keep`; manual and pre-restore ones stay."""
    automatic = [b.path for b in list_backups(directory) if is_automatic(b.reason)]
    removed = automatic[: max(len(automatic) - keep, 0)]
    for path in removed:
        path.unlink(missing_ok=True)
    return removed


class StartupBackup:
    """At most one backup per process, taken before the first startup data migration commits
    (spec 019 §2.2, §3). `pg_dump` uses its own connection: it sees the database without the
    open transaction's changes, i.e. as it was before the migration."""

    def __init__(self, database_url: str, data_dir: Path, *, enabled: bool) -> None:
        self.database_url = database_url
        self.directory = backups_dir(data_dir)
        self.enabled = enabled
        self.path: Path | None = None

    async def ensure(self) -> None:
        if not self.enabled or self.path is not None:
            return
        self.path = await asyncio.to_thread(dump, self.database_url, self.directory, STARTUP)


def _admin(url: URL) -> URL:
    return url.set(database="postgres")


async def connections(database_url: str) -> int:
    """Other sessions connected to the database."""
    url = make_url(database_url)
    engine = create_async_engine(_admin(url), isolation_level="AUTOCOMMIT")
    try:
        async with engine.connect() as conn:
            return await conn.scalar(
                text("SELECT count(*) FROM pg_stat_activity WHERE datname = :db"),
                {"db": url.database},
            )
    finally:
        await engine.dispose()


async def _recreate(database_url: str) -> None:
    url = make_url(database_url)
    engine = create_async_engine(_admin(url), isolation_level="AUTOCOMMIT")
    name = '"' + str(url.database).replace('"', '""') + '"'
    try:
        async with engine.connect() as conn:
            await conn.execute(text(f"DROP DATABASE IF EXISTS {name}"))
            await conn.execute(text(f"CREATE DATABASE {name}"))
    finally:
        await engine.dispose()


def restore(database_url: str, file: Path) -> None:
    """Recreates the database from `file`. The caller has checked that nobody is connected and
    has taken a pre-restore backup."""
    if not file.is_file():
        raise BackupError(f"{file}: no such file")
    asyncio.run(_recreate(database_url))
    url, env = _libpq(database_url)
    _run(["pg_restore", "--no-owner", "--exit-on-error", "--dbname", url, str(file)], env)

"""Process log: stdout plus rotated files in `VA_DATA_DIR/logs` (spec 044).

One file per role (`api.log`, `worker.log`, `cli.log`): a `TimedRotatingFileHandler` cannot
safely share a file between processes — two of them rename it at midnight and lose records.
"""

import logging
import re
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path

from vacancy_aggregator.config.env import EnvSettings, get_env

LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"
LOG_BACKUP_COUNT = 7  # current file + 7 days of history
LOG_ROLES = ("api", "worker", "cli")
NOISY_LOGGERS = ("httpx", "telethon", "sqlalchemy.engine", "alembic")

_MARKER = "_va_handler"
_ROLE_ATTR = "_va_log_role"


def _parse_level(raw: str | int | None) -> int | None:
    if raw is None:
        return None
    if isinstance(raw, int):
        return raw
    return logging.getLevelNamesMapping().get(raw.strip().upper())


def _safe_role(role: str) -> str | None:
    name = re.sub(r"[^a-z0-9_-]", "", role.strip().lower())
    return name if name in LOG_ROLES else None


def _drop(root: logging.Logger, kind: str) -> None:
    for handler in list(root.handlers):
        if getattr(handler, _MARKER, None) == kind:
            root.removeHandler(handler)
            handler.close()


def _console(root: logging.Logger) -> None:
    _drop(root, "console")
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter(LOG_FORMAT))
    setattr(handler, _MARKER, "console")
    root.addHandler(handler)


def _file(root: logging.Logger, role: str, settings: EnvSettings) -> Path | None:
    path = settings.logs_dir / f"{role}.log"
    for handler in list(root.handlers):
        if getattr(handler, _MARKER, None) == "file" and getattr(handler, _ROLE_ATTR, None) == role:
            return path  # already set up (called again in the same process)
    _drop(root, "file")
    try:
        settings.logs_dir.mkdir(parents=True, exist_ok=True)
        handler = TimedRotatingFileHandler(
            path,
            when="midnight",
            backupCount=LOG_BACKUP_COUNT,
            encoding="utf-8",
            delay=True,
        )
    except OSError as exc:
        logging.getLogger(__name__).warning("file logging is off: %s", exc)
        return None
    handler.setFormatter(logging.Formatter(LOG_FORMAT))
    setattr(handler, _MARKER, "file")
    setattr(handler, _ROLE_ATTR, role)
    root.addHandler(handler)
    return path


def setup_logging(
    role: str | None = None,
    *,
    level: str | int | None = None,
    env: EnvSettings | None = None,
) -> Path | None:
    """Log to stdout and, for a known role, to `env.logs_dir/<role>.log`.

    The level comes from `level`, then `VA_LOG_LEVEL`, then INFO; an unknown value warns and
    falls back to INFO. A file that cannot be opened does not stop the process. Returns the
    file path or None.
    """
    settings = env or get_env()
    raw = level if level is not None else settings.log_level
    resolved = _parse_level(raw)
    root = logging.getLogger()
    root.setLevel(logging.INFO if resolved is None else resolved)
    _console(root)
    for noisy in NOISY_LOGGERS:
        logging.getLogger(noisy).setLevel(logging.WARNING)
    if resolved is None:
        logging.getLogger(__name__).warning("unknown log level %r, using INFO", raw)
    if role is None:
        return None
    safe = _safe_role(role)
    if safe is None:
        logging.getLogger(__name__).warning("unknown log role %r, no log file", role)
        return None
    return _file(root, safe, settings)


def reset_logging() -> None:
    """Remove the handlers installed here (tests; also keeps the global logger clean)."""
    root = logging.getLogger()
    _drop(root, "console")
    _drop(root, "file")
    root.setLevel(logging.WARNING)

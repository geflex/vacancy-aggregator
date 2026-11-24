"""Rotated log files in VA_DATA_DIR/logs (spec 044)."""

import logging
import logging.handlers
from datetime import datetime
from pathlib import Path

import pytest
from typer.testing import CliRunner

from vacancy_aggregator import cli
from vacancy_aggregator.config.env import EnvSettings, get_env
from vacancy_aggregator.config.logs import reset_logging, setup_logging
from vacancy_aggregator.config.models import Settings
from vacancy_aggregator.runs.pipeline import RunResult


@pytest.fixture(autouse=True)
def clean_logging(monkeypatch: pytest.MonkeyPatch):
    """Our handlers are global: no test may keep writing into another test's tmp_path."""
    monkeypatch.delenv("VA_LOG_LEVEL", raising=False)
    monkeypatch.delenv("VA_LOG_DIR", raising=False)
    monkeypatch.delenv("VA_LOG_ROLE", raising=False)
    reset_logging()
    yield
    reset_logging()


def env_for(tmp_path: Path, **values: str) -> EnvSettings:
    return EnvSettings(_env_file=None, VA_DATA_DIR=str(tmp_path), **values)


def handlers(kind: str) -> list[logging.Handler]:
    return [h for h in logging.getLogger().handlers if getattr(h, "_va_handler", None) == kind]


def flush_files() -> None:
    for handler in handlers("file"):
        handler.flush()


def test_file_of_the_role_keeps_format_and_message(tmp_path: Path) -> None:
    path = setup_logging("worker", level=logging.INFO, env=env_for(tmp_path))
    assert path == tmp_path / "logs" / "worker.log"
    log = logging.getLogger("vacancy_aggregator.test")
    log.info("run finished")
    log.warning("browser closed slowly")
    flush_files()
    lines = path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    assert "INFO vacancy_aggregator.test: run finished" in lines[0]
    assert "WARNING vacancy_aggregator.test: browser closed slowly" in lines[1]
    assert lines[0][:4].isdigit()  # asctime first, the same format as stdout


def test_level_comes_from_the_environment(tmp_path: Path) -> None:
    env = env_for(tmp_path, VA_LOG_LEVEL="warning")
    path = setup_logging("cli", env=env)
    logging.getLogger("vacancy_aggregator.test").info("not written")
    logging.getLogger("vacancy_aggregator.test").warning("written")
    flush_files()
    assert path is not None
    content = path.read_text(encoding="utf-8")
    assert "not written" not in content
    assert "written" in content


def test_debug_level_is_lower_case_insensitive(tmp_path: Path) -> None:
    path = setup_logging("worker", env=env_for(tmp_path, VA_LOG_LEVEL="debug"))
    logging.getLogger("vacancy_aggregator.test").debug("next run at 10:00")
    flush_files()
    assert path is not None
    assert "DEBUG vacancy_aggregator.test: next run at 10:00" in path.read_text(encoding="utf-8")


def test_unknown_level_falls_back_to_info(tmp_path: Path) -> None:
    path = setup_logging("worker", level="LOUD", env=env_for(tmp_path))
    assert logging.getLogger().level == logging.INFO
    logging.getLogger("vacancy_aggregator.test").info("kept")
    flush_files()
    assert path is not None
    assert "kept" in path.read_text(encoding="utf-8")


def test_repeated_setup_does_not_duplicate_handlers(tmp_path: Path) -> None:
    env = env_for(tmp_path)
    setup_logging("api", env=env)
    setup_logging("api", env=env)
    assert len(handlers("console")) == 1
    assert len(handlers("file")) == 1


def test_setup_without_a_role_keeps_the_file(tmp_path: Path) -> None:
    env = env_for(tmp_path)
    setup_logging("worker", env=env)
    assert setup_logging(None, env=env) is None
    assert len(handlers("file")) == 1


def test_unknown_role_writes_no_file(tmp_path: Path) -> None:
    assert setup_logging("../escape", env=env_for(tmp_path)) is None
    assert handlers("file") == []


def test_rotation_keeps_seven_days(tmp_path: Path) -> None:
    path = setup_logging("worker", env=env_for(tmp_path))
    logging.getLogger("vacancy_aggregator.test").info("before rollover")
    flush_files()
    [handler] = handlers("file")
    assert isinstance(handler, logging.handlers.TimedRotatingFileHandler)
    assert handler.when.lower() == "midnight"
    assert handler.backupCount == 7
    handler.doRollover()
    dated = path.with_name(f"{path.name}.{datetime.now():%Y-%m-%d}")
    assert dated.is_file()
    assert "before rollover" in dated.read_text(encoding="utf-8")


def test_unwritable_directory_does_not_raise(tmp_path: Path) -> None:
    (tmp_path / "logs").write_text("not a directory", encoding="utf-8")
    assert setup_logging("worker", env=env_for(tmp_path)) is None
    assert len(handlers("console")) == 1
    assert handlers("file") == []


def test_log_dir_override(tmp_path: Path) -> None:
    target = tmp_path / "elsewhere"
    path = setup_logging("worker", env=env_for(tmp_path, VA_LOG_DIR=str(target)))
    assert path == target / "worker.log"


def test_fetch_writes_to_the_cli_log(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VA_DATA_DIR", str(tmp_path))
    get_env.cache_clear()
    settings = Settings(keywords=["python"], sources=[{"id": "s1", "platform": "talanto"}])
    monkeypatch.setattr(cli, "_load", lambda path: cli.LoadedConfig(settings, None, Path("s.yaml")))

    async def run_batch(ids, settings, *, trigger, options):
        logging.getLogger("vacancy_aggregator.test").warning("connector warning")
        return [RunResult(1, ids[0], "s1", trigger, status="success")]

    monkeypatch.setattr("vacancy_aggregator.scheduler.batch.run_batch", run_batch)
    result = CliRunner().invoke(cli.app, ["fetch", "s1"])
    get_env.cache_clear()

    assert result.exit_code == 0, result.output
    log = tmp_path / "logs" / "cli.log"
    assert log.is_file()
    assert "WARNING vacancy_aggregator.test: connector warning" in log.read_text(encoding="utf-8")

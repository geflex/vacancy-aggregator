"""`va` command line interface."""

import asyncio
import contextlib
import os
from pathlib import Path
from typing import TYPE_CHECKING, Annotated

import typer
from alembic import command
from alembic.config import Config

from vacancy_aggregator.config import PLATFORMS, ConfigError, LoadedConfig, get_env, load_config
from vacancy_aggregator.config.logs import setup_logging

app = typer.Typer(help="Vacancy aggregator", no_args_is_help=True)
config_app = typer.Typer(help="settings.yaml", no_args_is_help=True)
db_app = typer.Typer(help="Database migrations", no_args_is_help=True)
app.add_typer(config_app, name="config")
tg_app = typer.Typer(help="Telegram account", no_args_is_help=True)
notify_app = typer.Typer(help="Notifications", no_args_is_help=True)
app.add_typer(notify_app, name="notify")
app.add_typer(db_app, name="db")
app.add_typer(tg_app, name="tg")
cv_app = typer.Typer(help="Resumes", no_args_is_help=True)
app.add_typer(cv_app, name="cv")
prompts_app = typer.Typer(help="prompts.yaml", no_args_is_help=True)
app.add_typer(prompts_app, name="prompts")
llm_app = typer.Typer(help="llm.yaml", no_args_is_help=True)
app.add_typer(llm_app, name="llm")

if TYPE_CHECKING:
    from alembic.script import ScriptDirectory

MIGRATIONS_DIR = Path(__file__).parent / "db" / "migrations"

ConfigPath = Annotated[
    Path | None,
    typer.Option("--config", "-c", help="Path to settings.yaml (default: VA_CONFIG_PATH)"),
]


@app.callback()
def _main(verbose: Annotated[bool, typer.Option("--verbose", "-v")] = False) -> None:
    if verbose:  # also inherited by the uvicorn reload child (spec 044 §2.3)
        os.environ["VA_LOG_LEVEL"] = "DEBUG"
    setup_logging()


def _load(path: Path | None) -> LoadedConfig:
    path = path or get_env().config_path
    try:
        return load_config(path)
    except ConfigError as exc:
        typer.secho(f"✗ {exc.path}", fg=typer.colors.RED, err=True)
        for error in exc.errors:
            typer.echo(f"  - {error}", err=True)
        raise typer.Exit(1) from exc


@prompts_app.command("migrate")
def prompts_migrate(
    dry_run: Annotated[bool, typer.Option("--dry-run", help="Show the plan only")] = False,
) -> None:
    """Move inline prompts of llm.yaml/chat.yaml into prompts.yaml (spec 050 §8.2)."""
    from vacancy_aggregator.prompts.migrate import MigrationError, apply, summary

    env = get_env()
    try:
        result = apply(
            env.llm_path, env.llm_path.parent / "chat.yaml", env.prompts_path, dry_run=dry_run
        )
    except MigrationError as exc:
        typer.secho(f"✗ {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(1) from exc
    typer.echo(summary(result))
    if dry_run:
        typer.echo("сухой прогон: файлы не изменены")
        return
    for backup in result.backups:
        typer.echo(f"резервная копия: {backup}")


@llm_app.command("migrate")
def llm_migrate(
    dry_run: Annotated[bool, typer.Option("--dry-run", help="Show the plan only")] = False,
) -> None:
    """Merge old llm.yaml presets and chat.yaml into the single llm.yaml (spec 055 §10)."""
    from vacancy_aggregator.llm.migrate import MigrationError, apply

    env = get_env()
    chat_path = env.llm_path.parent / "chat.yaml"
    try:
        result, backups = apply(env.llm_path, chat_path, dry_run=dry_run)
    except MigrationError as exc:
        typer.secho(f"✗ {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(1) from exc
    typer.secho(f"✓ {env.llm_path}", fg=typer.colors.GREEN)
    typer.echo(f"providers: {len(result.data.get('providers') or [])}")
    typer.echo(f"commands:  {len(result.data.get('commands') or [])}")
    for warning in result.warnings:
        typer.secho(f"  ! {warning}", fg=typer.colors.YELLOW)
    if dry_run:
        typer.echo("сухой прогон: файлы не изменены")
        return
    for backup in backups:
        typer.echo(f"резервная копия: {backup}")


@config_app.command("check")
def config_check(path: ConfigPath = None) -> None:
    """Validate settings.yaml and print a summary."""
    loaded = _load(path)
    settings = loaded.settings
    typer.secho(f"✓ {loaded.path}", fg=typer.colors.GREEN)
    for warning in loaded.warnings:
        typer.secho(f"  ! {warning}", fg=typer.colors.YELLOW)
    typer.echo(f"keywords: {', '.join(settings.keywords)}")
    if settings.exclude_keywords:
        typer.echo(f"exclude:  {', '.join(settings.exclude_keywords)}")
    typer.echo(f"sources ({len(settings.sources)}):")
    for source in settings.sources:
        state = "" if source.enabled else "  [disabled]"
        typer.echo(
            f"  {source.id:<24} {source.platform:<9} every {settings.schedule_for(source)}{state}"
        )


def alembic_config() -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS_DIR))
    return cfg


async def _current_revisions(database_url: str) -> tuple[str, ...]:
    from alembic.runtime.migration import MigrationContext
    from sqlalchemy import pool
    from sqlalchemy.ext.asyncio import create_async_engine

    engine = create_async_engine(database_url, poolclass=pool.NullPool)
    try:
        async with engine.connect() as conn:
            return await conn.run_sync(lambda c: MigrationContext.configure(c).get_current_heads())
    finally:
        await engine.dispose()


def migration_steps(
    script: "ScriptDirectory", current: tuple[str, ...], target: str, *, up: bool
) -> list[str] | None:
    """Revisions an upgrade (`up`) or a downgrade to `target` would apply; None if that cannot be
    told (e.g. a relative target) — then a backup is taken anyway (spec 019 §2.1)."""
    lower: str | tuple[str, ...] | None = current or None
    try:
        if up:
            revisions = script.iterate_revisions(target, lower)
        else:
            revisions = script.iterate_revisions(lower, target)
        return [r.revision for r in revisions]
    except Exception:  # alembic raises a variety of errors here
        return None


def _backup_before_migration(target: str, *, up: bool) -> None:
    """Spec 019: a backup before a migration that changes the revision; none if nothing to do."""
    from alembic.script import ScriptDirectory

    from vacancy_aggregator.db.backup import BackupError, backups_dir, dump

    env = get_env()
    if not env.db_backup:
        return
    current = asyncio.run(_current_revisions(env.database_url))
    steps = migration_steps(ScriptDirectory.from_config(alembic_config()), current, target, up=up)
    if steps == []:
        return
    # an upgrade names the newest revision it applies (newest first), a downgrade its target
    to = steps[0] if up and steps else target
    reason = f"alembic-{'+'.join(current) or 'base'}-{to}"
    try:
        path = dump(env.database_url, backups_dir(env.data_dir), _safe(reason))
    except BackupError as exc:
        typer.secho(f"✗ no backup, migration not applied: {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(1) from exc
    typer.echo(f"backup: {path}")


def _safe(reason: str) -> str:
    return "".join(c if c.isalnum() or c in "-_+." else "_" for c in reason)


@db_app.command("upgrade")
def db_upgrade(revision: str = "head") -> None:
    """Apply migrations (after a backup, spec 019)."""
    _backup_before_migration(revision, up=True)
    command.upgrade(alembic_config(), revision)
    _analyst_role_password()
    _interview_checkpointer()


def _analyst_role_password() -> None:
    """The analyst's role gets its password from the environment (spec 025 §5 p.1)."""
    from vacancy_aggregator.analyst.role import ROLE, set_password

    env = get_env()
    if env.analyst_db_password is None:
        return
    if asyncio.run(set_password(env.database_url, env.analyst_db_password.get_secret_value())):
        typer.echo(f"{ROLE}: password set")


def _interview_checkpointer() -> None:
    """The checkpointer's own tables in schema `langgraph` (spec 026 §6), once it is there."""
    from vacancy_aggregator.interview.checkpoint import setup

    if asyncio.run(setup(get_env().database_url)):
        typer.echo("langgraph checkpointer: ready")


@db_app.command("downgrade")
def db_downgrade(revision: str) -> None:
    """Revert migrations down to REVISION (after a backup, spec 019)."""
    _backup_before_migration(revision, up=False)
    command.downgrade(alembic_config(), revision)


@db_app.command("backup")
def db_backup() -> None:
    """Back the database up now (kept until deleted by hand)."""
    from vacancy_aggregator.db.backup import MANUAL, BackupError, backups_dir, dump

    env = get_env()
    try:
        typer.echo(dump(env.database_url, backups_dir(env.data_dir), MANUAL))
    except BackupError as exc:
        typer.secho(f"✗ {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(1) from exc


@db_app.command("backups")
def db_backups() -> None:
    """List database backups, oldest first."""
    from vacancy_aggregator.db.backup import backups_dir, list_backups

    directory = backups_dir(get_env().data_dir)
    items = list_backups(directory)
    if not items:
        typer.echo(f"no backups in {directory}")
    for item in items:
        size = f"{item.size / 1024 / 1024:.1f} MB"
        typer.echo(f"{item.created:%Y-%m-%d %H:%M:%S}  {size:>9}  {item.path}")


@db_app.command("restore")
def db_restore(
    file: Path,
    yes: Annotated[bool, typer.Option("--yes", help="Do not ask for confirmation")] = False,
) -> None:
    """Recreate the database from a backup (a backup of the current state is taken first)."""
    from sqlalchemy.engine import make_url

    from vacancy_aggregator.db.backup import (
        PRE_RESTORE,
        BackupError,
        backups_dir,
        connections,
        dump,
        restore,
    )

    env = get_env()
    if not file.is_file():
        typer.secho(f"✗ {file}: no such file", fg=typer.colors.RED, err=True)
        raise typer.Exit(1)
    if busy := asyncio.run(connections(env.database_url)):
        typer.secho(
            f"✗ {busy} connection(s) to the database: stop the API and the worker first "
            "(docker compose stop api worker)",
            fg=typer.colors.RED,
            err=True,
        )
        raise typer.Exit(1)
    database = make_url(env.database_url).database
    if not yes and not typer.confirm(f"Replace database {database!r} with {file}?"):
        raise typer.Exit(1)
    try:
        before = dump(env.database_url, backups_dir(env.data_dir), PRE_RESTORE)
        typer.echo(f"backup of the current state: {before}")
        restore(env.database_url, file)
    except BackupError as exc:
        typer.secho(f"✗ {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(1) from exc
    typer.secho(f"✓ database {database!r} restored from {file}", fg=typer.colors.GREEN)


@db_app.command("revision")
def db_revision(message: Annotated[str, typer.Option("-m")], autogenerate: bool = True) -> None:
    """Create a new migration (autogenerated from models by default)."""
    command.revision(alembic_config(), message=message, autogenerate=autogenerate)


@app.command()
def fetch(
    source_id: Annotated[str | None, typer.Argument(help="Source id from settings.yaml")] = None,
    platform: Annotated[
        str | None, typer.Option(help=f"All sources of: {', '.join(PLATFORMS)}")
    ] = None,
    all_: Annotated[bool, typer.Option("--all", help="All enabled sources")] = False,
    headed: Annotated[bool, typer.Option(help="Visible browser (web platforms)")] = False,
    trace: Annotated[bool, typer.Option(help="Playwright trace into data/traces/")] = False,
    record: Annotated[
        Path | None, typer.Option(help="Save raw responses into DIR (fixtures)")
    ] = None,
    path: ConfigPath = None,
) -> None:
    """Run collection for one source, a platform or all sources."""
    from vacancy_aggregator.connectors.base import FetchOptions
    from vacancy_aggregator.scheduler.batch import run_batch

    settings = _load(path).settings
    if sum(bool(x) for x in (source_id, platform, all_)) != 1:
        raise typer.BadParameter("give exactly one of SOURCE_ID, --platform, --all")
    if source_id:
        try:
            ids = [settings.source(source_id).id]
        except KeyError:
            raise typer.BadParameter(f"unknown source {source_id!r}") from None
    else:
        ids = [s.id for s in settings.sources if s.enabled and (all_ or s.platform == platform)]
        if not ids:
            raise typer.BadParameter("no enabled sources match")
    options = FetchOptions(headed=headed, trace=trace, record_dir=record)
    setup_logging("cli")  # the run's warnings also land in data/logs/cli.log (spec 044)
    results = asyncio.run(run_batch(ids, settings, trigger="cli", options=options))

    failed = False
    for r in results:
        color = {"success": typer.colors.GREEN, "partial": typer.colors.YELLOW}.get(
            r.status, typer.colors.RED
        )
        typer.secho(
            f"{r.source_id:<24} {r.status:<8} fetched={r.fetched} matched={r.matched} "
            f"new={r.created} updated={r.updated} excluded={r.skipped}"
            + (f" hidden_language={r.hidden_language}" if r.hidden_language else "")
            + (f" deleted_language={r.deleted_language}" if r.deleted_language else ""),
            fg=color,
        )
        if r.error:
            typer.echo(f"  {r.error}")
        failed |= r.status == "failed"
    raise typer.Exit(1 if failed else 0)


@app.command()
def extract(
    source: Annotated[str | None, typer.Option(help="Only this source id")] = None,
) -> None:
    """Re-run metadata extraction for stored vacancies (after improving the rules)."""
    from vacancy_aggregator.db.session import get_sessionmaker
    from vacancy_aggregator.domain.vacancies import reextract

    async def _run() -> int:
        async with get_sessionmaker().begin() as session:
            return await reextract(session, source)

    typer.echo(f"updated {asyncio.run(_run())} vacancies")


@app.command()
def companies() -> None:
    """Attach company spellings missing from the registry, drop unused companies (spec 021)."""
    from vacancy_aggregator.companies.registry import sync_all
    from vacancy_aggregator.db.session import get_sessionmaker

    async def _run() -> tuple[int, int]:
        async with get_sessionmaker().begin() as session:
            return await sync_all(session)

    added, dropped = asyncio.run(_run())
    typer.echo(f"added {added} company names, dropped {dropped} unused companies")


@cv_app.command("backfill-alt")
def cv_backfill_alt(
    apply: Annotated[
        bool, typer.Option("--apply", help="Write the second version (default: a dry run)")
    ] = False,
) -> None:
    """Build the second language of old snapshots from their stored base (spec 033 §8)."""
    from vacancy_aggregator.db.session import get_sessionmaker
    from vacancy_aggregator.domain import cv_library as library
    from vacancy_aggregator.domain.applications import ResumeStore
    from vacancy_aggregator.skills import SkillStore

    env = get_env()
    registry = SkillStore(env.skills_path).load()
    resumes = ResumeStore(env.data_dir)

    async def _run() -> tuple[int, int]:
        built = skipped = 0
        written: list[str] = []
        try:
            async with get_sessionmaker().begin() as session:
                for snapshot in await library.snapshots_to_backfill(session):
                    other = "en" if (snapshot.lang or "ru") == "ru" else "ru"
                    result = await library.backfill_alt(
                        session, resumes, snapshot, registry, write=apply
                    )
                    written += result.written
                    label = f"{snapshot.id:>4} «{snapshot.name}»: {snapshot.lang or '?'} → {other}"
                    if result.built:
                        built += 1
                        typer.echo(f"{label}: " + ("собрано" if apply else "соберётся"))
                    else:
                        skipped += 1
                        typer.echo(f"{label}: пропущен — {result.error or 'неизвестно'}")
        except BaseException:
            for path in written:
                resumes.delete(path)
            raise
        return built, skipped

    built, skipped = asyncio.run(_run())
    typer.echo(f"{'written' if apply else 'would build'}: {built}; skipped: {skipped}")


@app.command()
def dedup(path: ConfigPath = None) -> None:
    """Recompute stale similar pairs and run auto-linking (the worker does it by itself)."""
    from vacancy_aggregator.db.session import get_sessionmaker
    from vacancy_aggregator.domain.autolink import maintain

    settings = _load(path).settings
    recomputed, linked = asyncio.run(maintain(get_sessionmaker(), settings.dedup))
    typer.echo(f"recomputed {recomputed} vacancies, auto-linked {linked}")


@app.command()
def ask(
    question: Annotated[str, typer.Argument(help="The question about the collected vacancies")],
    command: Annotated[str | None, typer.Option(help="Analyst command id from llm.yaml")] = None,
    as_json: Annotated[bool, typer.Option("--json", help="The final result as JSON")] = False,
    path: ConfigPath = None,
) -> None:
    """Ask the analyst (spec 025 §7.4): exit code 0 — answered, 1 — no answer, 2 — set-up error."""
    import json

    from vacancy_aggregator.analyst import service
    from vacancy_aggregator.db.session import get_sessionmaker
    from vacancy_aggregator.llm.secrets import get_secret_store
    from vacancy_aggregator.llm.store import get_llm_store
    from vacancy_aggregator.skills import get_skill_store

    settings = _load(path).settings
    try:
        prepared = service.prepare(
            get_llm_store().load(), get_secret_store(), get_env(), settings.analyst, command
        )
    except service.AnalystUnavailable as exc:
        typer.secho(f"✗ {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(2) from exc

    final: dict[str, object] = {"question": question}

    def show(event: dict[str, object]) -> None:
        if as_json:
            return
        if found := event.get("lookup"):
            assert isinstance(found, dict)
            typer.secho(f"\n? {found['dictionary']} «{found['query']}»", fg=typer.colors.CYAN)
            if found["error"]:
                typer.secho(f"→ {found['error']}", fg=typer.colors.YELLOW)
            else:
                values = ", ".join(str(r[0]) for r in found["rows"][:10])
                typer.echo(f"→ {found['total']}: {values}")
        elif attempt := event.get("attempt"):
            assert isinstance(attempt, dict)
            typer.secho(f"\n#{attempt['n']} {attempt['reasoning']}", fg=typer.colors.CYAN)
            typer.echo(str(attempt["sql"] or ""))
            if attempt["error"]:
                typer.secho(f"→ {attempt['error']}", fg=typer.colors.YELLOW)
            else:
                typer.echo(f"→ {attempt['rows']} rows")
        elif "answer" in event:
            result = event.get("result") or {}
            assert isinstance(result, dict)
            typer.echo("\n" + " | ".join(result.get("columns", [])))
            for row in result.get("rows", [])[:30]:
                typer.echo(" | ".join("" if v is None else str(v) for v in row))
            typer.secho(f"\n{event['answer']}", bold=True)
        elif "no_answer" in event:
            typer.secho(f"\n{event['no_answer']}", fg=typer.colors.RED)
        elif "error" in event:
            typer.secho(f"\n✗ {event['error']}", fg=typer.colors.RED, err=True)
        elif event.get("done"):
            tokens = event["tokens"]
            assert isinstance(tokens, dict)
            typer.echo(
                f"\n{event['status']} · {tokens['input']}+{tokens['output']} tokens"
                f" · {event['duration_ms']} ms"
            )

    async def _run() -> None:
        registry = get_skill_store().load()
        async for event in service.run_stream(get_sessionmaker(), prepared, question, registry):
            final.update(event)
            show(event)

    asyncio.run(_run())
    if as_json:
        typer.echo(json.dumps(final, ensure_ascii=False, default=str))
    if final.get("status") != "done":
        raise typer.Exit(1)


def _show_qr(url: str, svg_path: Path) -> None:
    import qrcode
    import qrcode.image.svg

    qr = qrcode.QRCode(border=2)
    qr.add_data(url)
    qr.make(fit=True)
    svg_path.parent.mkdir(parents=True, exist_ok=True)
    qr.make_image(image_factory=qrcode.image.svg.SvgPathImage).save(str(svg_path))
    typer.echo("\033[2J\033[H", nl=False)  # clear screen: a fresh code replaces the old one
    qr.print_ascii(invert=True)
    typer.echo(
        "Отсканируйте в приложении Telegram: Настройки → Устройства → Подключить устройство.\n"
        f"Если код в терминале не читается, откройте картинку: {svg_path}\n"
        "Код обновляется каждые ~30 секунд, ждём…"
    )


async def _qr_login(client, svg_path: Path) -> None:
    from telethon import errors

    qr = await client.qr_login()
    try:
        while True:
            _show_qr(qr.url, svg_path)
            try:
                await qr.wait(timeout=30)
                return
            except TimeoutError:
                await qr.recreate()  # the token expired: show a new code
            except errors.SessionPasswordNeededError:
                break
        while True:  # 2FA: the QR scan is confirmed, now the cloud password
            try:
                await client.sign_in(password=typer.prompt("Пароль 2FA", hide_input=True))
                return
            except errors.PasswordHashInvalidError:
                typer.secho("Неверный пароль", fg=typer.colors.RED)
    finally:
        await asyncio.to_thread(svg_path.unlink, missing_ok=True)


@tg_app.command("login")
def tg_login(
    phone: Annotated[
        bool, typer.Option("--phone", help="Log in with phone + code instead of QR")
    ] = False,
) -> None:
    """Log into the Telegram user account (QR code by default; 2FA password if set)."""
    from vacancy_aggregator.connectors.base import ConnectorError
    from vacancy_aggregator.connectors.telegram import make_client, save_session

    env = get_env()

    async def _run() -> str:
        try:
            client = make_client(env)
        except ConnectorError as exc:
            raise typer.BadParameter(str(exc)) from exc
        await client.connect()
        try:
            if phone:
                await client.start(
                    phone=lambda: typer.prompt("Телефон (+7...)"),
                    code_callback=lambda: typer.prompt("Код из Telegram"),
                    password=lambda: typer.prompt("Пароль 2FA", hide_input=True),
                )
            else:
                await _qr_login(client, env.data_dir / "telegram-login-qr.svg")
            me = await client.get_me()
            path = save_session(env, client)
        finally:
            await client.disconnect()
        return f"✓ вошли как @{me.username or me.id}, сессия: {path}"

    typer.secho(asyncio.run(_run()), fg=typer.colors.GREEN)


@app.command()
def api(
    host: str = "127.0.0.1",
    port: int = 8077,
    reload: Annotated[bool, typer.Option(help="Auto-reload on code changes (dev)")] = False,
) -> None:
    """Serve the HTTP API (and the built frontend)."""
    import uvicorn

    if reload and "/.stand/" in os.environ.get("VA_CONFIG_PATH", ""):
        # A stand runs next to an IDE that may have used up the inotify watches: polling is slower
        # but keeps `--reload` alive (the API of a stand, not the main dev server).
        os.environ.setdefault("WATCHFILES_FORCE_POLLING", "1")

    # Watch only the package: the worktree also holds `.venv` and `node_modules`, and a recursive
    # watch of them exhausts the inotify limit — Vite then cannot watch its sources at all.
    # The reload child does not run this callback, so it learns its log role from the environment
    # and sets logging up in `create_app` (spec 044 §2.5). `log_config=None` sends uvicorn's own
    # records (start, errors, access) to the root logger and thus to the same file.
    os.environ.setdefault("VA_LOG_ROLE", "api")
    package = Path(__file__).resolve().parent
    uvicorn.run(
        "vacancy_aggregator.api.app:create_app",
        factory=True,
        host=host,
        port=port,
        reload=reload,
        reload_dirs=[str(package)] if reload else None,
        log_config=None,
    )


@app.command()
def worker(path: ConfigPath = None) -> None:
    """Run the scheduler + manual run queue + config reload (long-running)."""
    from vacancy_aggregator.db.session import get_sessionmaker
    from vacancy_aggregator.scheduler.worker import Worker

    loaded = _load(path)
    env = get_env()
    if path is not None:
        env = env.model_copy(update={"config_path": path})
    setup_logging("worker")  # warnings of runs and connectors land in data/logs/worker.log
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(Worker(env, get_sessionmaker(), loaded.settings).run_forever())


@notify_app.command("test")
def notify_test(path: ConfigPath = None) -> None:
    """Send a test message to notifications.chat_id."""
    from vacancy_aggregator.notify.telegram_bot import send_message

    settings = _load(path).settings
    env = get_env()
    if env.telegram_bot_token is None:
        raise typer.BadParameter("TELEGRAM_BOT_TOKEN is not set in .env")
    if settings.notifications.chat_id is None:
        raise typer.BadParameter("notifications.chat_id is not set in settings.yaml")
    asyncio.run(
        send_message(
            env.telegram_bot_token.get_secret_value(),
            settings.notifications.chat_id,
            "✅ Агрегатор вакансий: тестовое уведомление",
        )
    )
    typer.secho("✓ sent", fg=typer.colors.GREEN)


@notify_app.command("digest")
def notify_digest(path: ConfigPath = None) -> None:
    """Render and send the digest for the current period (spec 039 §6)."""
    from vacancy_aggregator.notify.digest import run_digest

    settings = _load(path).settings
    result = asyncio.run(run_digest(settings, get_env(), manual=True))
    if result.error:
        typer.secho(f"✗ {result.error}", fg=typer.colors.RED, err=True)
        raise typer.Exit(1)
    if result.empty:
        typer.echo("empty: nothing to send")
    elif result.sent:
        typer.secho("✓ sent", fg=typer.colors.GREEN)


@notify_app.command("chat-id")
def notify_chat_id() -> None:
    """Show chat ids that recently wrote to the bot (send /start to the bot first)."""
    import httpx

    env = get_env()
    if env.telegram_bot_token is None:
        raise typer.BadParameter("TELEGRAM_BOT_TOKEN is not set in .env")
    token = env.telegram_bot_token.get_secret_value()
    updates = httpx.get(f"https://api.telegram.org/bot{token}/getUpdates", timeout=20).json()
    chats = {}
    for update in updates.get("result", []):
        message = update.get("message") or update.get("my_chat_member") or {}
        chat = message.get("chat")
        if chat:
            chats[chat["id"]] = chat.get("title") or chat.get("username") or chat.get("first_name")
    if not chats:
        typer.echo("no messages yet: write /start to the bot and run again")
    for chat_id, name in chats.items():
        typer.echo(f"{chat_id}\t{name}")


if __name__ == "__main__":
    app()

#!/usr/bin/env python3
"""Стенд из ветки (worktree): копия dev-БД + API + фронт (+ воркер по флагу).

Основная БД и data/ не трогаются: на время стенда создаётся база `va_stand_<worktree>`
(копия `va` через pg_dump/pg_restore в контейнере postgres), на неё накатываются миграции
ветки; конфиг и нужные файлы data/ копируются в `<worktree>/.stand/`.

    python3 scripts/stand.py up cv-markdown       # из корня: ветка, имя worktree или путь
    python3 scripts/stand.py up -d -w cv-markdown # фоном, с воркером
    python3 scripts/stand.py up --inputs          # с входными данными вакансий (спека 028)
    python3 scripts/stand.py up                   # без имени — текущий worktree
    python3 scripts/stand.py status               # все стенды
    python3 scripts/stand.py logs -f [-s api|front|worker] cv-markdown
    python3 scripts/stand.py cleanup cv-markdown

Если у ветки нет worktree, `up` создаёт его в `.claude/worktrees/<ветка>`, а `cleanup`
удаляет (только чистый; ветка остаётся). Без -d стенд живёт в терминале, Ctrl+C — cleanup;
с -d — `cleanup` отдельной командой. Только stdlib: скрипт можно запускать из main
для веток, где его ещё нет.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Collection
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

STAND_DIR = ".stand"
API_PORT_FROM = 8078  # 8077 — рабочий контейнер api
FRONT_PORT_FROM = 5174  # 5173 — `npm run dev` из основной копии
# Файлы data/, без которых стенд не похож на рабочее приложение. browser/ (профили Chromium)
# не копируем: они принадлежат root (docker) и не должны открываться двумя браузерами сразу.
DATA_ITEMS = ("secrets.yaml", "telegram.session.txt", "uploads", "cv-cache")
COLORS = {"api": "\033[36m", "front": "\033[35m", "worker": "\033[33m"}
RESET = "\033[0m"


class StandError(Exception):
    pass


# --- helpers -----------------------------------------------------------------------------------


def say(msg: str) -> None:
    print(f"[stand] {msg}", flush=True)


def run(
    cmd: list[str],
    *,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    capture: bool = False,
) -> str:
    result = subprocess.run(cmd, cwd=cwd, env=env, text=True, capture_output=capture, check=False)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip() if capture else ""
        raise StandError(
            f"команда завершилась с кодом {result.returncode}: {' '.join(cmd)}"
            + (f"\n{detail}" if detail else "")
        )
    return result.stdout if capture else ""


def git(cwd: Path, *args: str) -> str:
    return run(["git", "-C", str(cwd), *args], capture=True).strip()


def free_port(start: int, taken: Collection[int] = ()) -> int:
    for port in range(start, start + 200):
        if port in taken:
            continue
        with socket.socket() as sock:
            try:
                sock.bind(("127.0.0.1", port))
            except OSError:
                continue
            return port
    raise StandError(f"нет свободного порта начиная с {start}")


def read_dotenv(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        if value:  # как env_ignore_empty у EnvSettings
            values[key.strip()] = value
    return values


def alive(pgid: int) -> bool:
    # Свой дочерний процесс (режим без -d) после выхода — зомби, и killpg(…, 0) его «видит».
    with contextlib.suppress(ChildProcessError):
        os.waitpid(pgid, os.WNOHANG)
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


# --- layout --------------------------------------------------------------------------------------


def main_checkout(start: Path) -> Path:
    """Основная копия: там .env, data/, docker-compose.yml."""
    try:
        common = git(start, "rev-parse", "--path-format=absolute", "--git-common-dir")
    except StandError as exc:
        raise StandError(f"{start} — не git-репозиторий") from exc
    return Path(common).parent


def worktrees(main: Path) -> list[tuple[Path, str | None]]:
    """(путь, ветка) всех worktree репозитория, включая основную копию."""
    result: list[tuple[Path, str | None]] = []
    for block in git(main, "worktree", "list", "--porcelain").split("\n\n"):
        fields = dict(line.partition(" ")[::2] for line in block.splitlines())
        if "worktree" in fields:
            branch = fields.get("branch", "").removeprefix("refs/heads/") or None
            result.append((Path(fields["worktree"]), branch))
    return result


def branch_exists(main: Path, name: str) -> bool:
    refs = (f"refs/heads/{name}", f"refs/remotes/origin/{name}")
    return any(
        subprocess.run(
            ["git", "-C", str(main), "rev-parse", "--verify", "--quiet", ref],
            capture_output=True,
            check=False,
        ).returncode
        == 0
        for ref in refs
    )


class Stand:
    def __init__(self, root: Path, main: Path, *, created: bool = False) -> None:
        self.root = root
        self.main = main
        self.created = created  # worktree создан этим скриптом — cleanup его удалит
        self.dir = self.root / STAND_DIR
        self.state_file = self.dir / "state.json"
        slug = re.sub(r"[^a-z0-9]+", "_", self.root.name.lower()).strip("_") or "main"
        self.db = f"va_stand_{slug}"[:63]

    @classmethod
    def resolve(cls, target: str | None, *, create: bool) -> Stand:
        """target: ветка, имя каталога worktree или путь; None — текущий worktree."""
        cwd = Path.cwd()
        main = main_checkout(cwd)
        if target is None:
            return cls(Path(git(cwd, "rev-parse", "--show-toplevel")), main)
        if (path := Path(target).expanduser()).is_dir():
            return cls(Path(git(path.resolve(), "rev-parse", "--show-toplevel")), main)
        trees = worktrees(main)
        # Приоритет: ветка worktree > имя каталога > ветка `worktree-<имя>` (EnterWorktree).
        for match in (
            lambda path, branch: branch == target,
            lambda path, branch: path.name == target,
            lambda path, branch: branch == f"worktree-{target}",
        ):
            found = [(path, branch) for path, branch in trees if match(path, branch)]
            if len(found) > 1:
                paths = ", ".join(str(path) for path, _ in found)
                raise StandError(f"«{target}» подходит к нескольким worktree: {paths}")
            if found:
                path, branch = found[0]
                if branch not in (target, f"worktree-{target}") and branch_exists(main, target):
                    say(f"! {path.name} — worktree ветки {branch}, а не одноимённой ветки")
                return cls(path, main)
        if not branch_exists(main, target):
            raise StandError(f"нет ни worktree, ни ветки «{target}»")
        path = main / ".claude" / "worktrees" / re.sub(r"[^\w.-]+", "-", target)
        if not create:
            raise StandError(f"у ветки «{target}» нет worktree (и стенда)")
        if path.exists():
            raise StandError(f"{path} уже существует, но это не worktree ветки «{target}»")
        say(f"создаю worktree {path} для ветки {target}")
        run(["git", "-C", str(main), "worktree", "add", "--quiet", str(path), target])
        return cls(path, main, created=True)

    # state

    def load_state(self) -> dict | None:
        try:
            return json.loads(self.state_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def save_state(self, state: dict) -> None:
        self.dir.mkdir(exist_ok=True)
        self.state_file.write_text(json.dumps(state, indent=2), encoding="utf-8")

    # postgres (через контейнер основного docker compose: версия pg_dump совпадает с сервером)

    def compose(self, *args: str) -> list[str]:
        return [
            "docker",
            "compose",
            "--project-directory",
            str(self.main),
            "-f",
            str(self.main / "docker-compose.yml"),
            *args,
        ]

    def psql(self, sql: str) -> str:
        return run(
            self.compose(
                "exec",
                "-T",
                "postgres",
                "psql",
                "-U",
                "va",
                "-d",
                "postgres",
                "-v",
                "ON_ERROR_STOP=1",
                "-qAtc",
                sql,
            ),
            capture=True,
        )

    def check_postgres(self) -> None:
        try:
            self.psql("select 1")
        except StandError as exc:
            raise StandError(
                "postgres основного compose недоступен — "
                "`docker compose up -d postgres` в основной копии"
            ) from exc

    def copy_db(self, *, inputs: bool = False) -> None:
        """Без `inputs` — без данных `vacancy_inputs` (~100 МБ, спека 028 §3.5): таблица пустая."""
        say(f"копирую БД va → {self.db}{'' if inputs else ' (без vacancy_inputs)'}…")
        skip = "" if inputs else " --exclude-table-data=vacancy_inputs"
        started = time.monotonic()
        self.drop_db()
        self.psql(f'CREATE DATABASE "{self.db}"')
        run(
            self.compose(
                "exec",
                "-T",
                "postgres",
                "sh",
                "-c",
                f"pg_dump -U va -Fc{skip} va"
                f" | pg_restore -U va --no-owner --exit-on-error -d {self.db}",
            ),
            capture=True,
        )
        say(f"БД скопирована за {time.monotonic() - started:.0f} с")

    def check_revision(self) -> None:
        """База — копия main; ветка, отстающая по миграциям, её ревизию не знает."""
        sql = "SELECT version_num FROM alembic_version"
        revision = run(
            self.compose("exec", "-T", "postgres", "psql", "-U", "va", "-d", self.db, "-qAtc", sql),
            capture=True,
        ).strip()
        versions = self.root / "src" / "vacancy_aggregator" / "db" / "migrations" / "versions"
        pattern = re.compile(rf"^revision(: str)? = ['\"]{re.escape(revision)}['\"]", re.M)
        if revision and not any(pattern.search(f.read_text()) for f in versions.glob("*.py")):
            raise StandError(
                f"БД на миграции {revision}, которой нет в ветке — ветка отстаёт от main "
                "по миграциям; влей в неё main (merge/rebase) и подними стенд снова"
            )

    def drop_db(self) -> None:
        self.psql(f'DROP DATABASE IF EXISTS "{self.db}" WITH (FORCE)')

    def db_exists(self) -> bool:
        return self.psql(f"SELECT 1 FROM pg_database WHERE datname = '{self.db}'").strip() == "1"

    # files

    def copy_config(self) -> Path:
        """Конфиг ветки + рабочие (в т.ч. незакоммиченные) файлы основной копии,
        которые ветка не меняла: личные источники совпадают с копией БД, а правки ветки
        не теряются. Правки из UI стенда пишутся в .stand/config, а не в git."""
        target = self.dir / "config"
        shutil.rmtree(target, ignore_errors=True)
        shutil.copytree(self.root / "config", target)
        if self.root != self.main:
            base = git(self.root, "merge-base", "HEAD", git(self.main, "rev-parse", "HEAD"))
            changed = set(git(self.root, "diff", "--name-only", base, "--", "config").split())
            for line in git(self.root, "status", "--porcelain", "--", "config").splitlines():
                changed.add(line[3:].split(" -> ")[-1])
            for file in (self.main / "config").iterdir():
                if file.is_file() and f"config/{file.name}" not in changed:
                    shutil.copy2(file, target / file.name)
        return target / "settings.yaml"

    def copy_data(self) -> None:
        target = self.dir / "data"
        shutil.rmtree(target, ignore_errors=True)
        target.mkdir(parents=True)
        for name in DATA_ITEMS:
            src = self.main / "data" / name
            if not src.exists():
                continue
            try:
                if src.is_dir():
                    shutil.copytree(src, target / name)
                else:
                    shutil.copy2(src, target / name)
            except (OSError, shutil.Error) as exc:
                say(f"! не скопировал data/{name}: {exc}")

    def env(self, *, notify: bool) -> dict[str, str]:
        env = dict(os.environ)
        env.pop("VIRTUAL_ENV", None)  # uv должен взять .venv worktree, а не активированный
        env.update(read_dotenv(self.main / ".env"))
        url = urlsplit(env.get("DATABASE_URL", "postgresql+asyncpg://va:va@localhost:5434/va"))
        env["DATABASE_URL"] = urlunsplit(url._replace(path=f"/{self.db}"))
        env["VA_CONFIG_PATH"] = str(self.dir / "config" / "settings.yaml")
        env["VA_DATA_DIR"] = str(self.dir / "data")
        env["VA_DB_BACKUP"] = "0"  # спека 019: база стенда одноразовая
        # IDE can use up the inotify watches of the user: polling keeps `--reload` working.
        env["WATCHFILES_FORCE_POLLING"] = "1"
        if not notify:  # воркер стенда не должен дублировать уведомления в Telegram
            env.pop("TELEGRAM_BOT_TOKEN", None)
        return env


# --- processes -----------------------------------------------------------------------------------


def spawn(
    stand: Stand, name: str, cmd: list[str], cwd: Path, env: dict[str, str], *, foreground: bool
) -> subprocess.Popen:
    log = open(stand.dir / f"{name}.log", "a", encoding="utf-8")  # noqa: SIM115
    proc = subprocess.Popen(
        cmd,
        cwd=cwd,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE if foreground else log,
        stderr=subprocess.STDOUT,
        start_new_session=True,  # своя группа: Ctrl+C ловим мы и гасим всё по порядку
        text=True,
        bufsize=1,
    )
    if not foreground:
        log.close()
        return proc
    color = COLORS.get(name, "") if sys.stdout.isatty() else ""
    prefix = f"{color}{name:<6}|{RESET if color else ''} "

    def pump() -> None:
        assert proc.stdout is not None
        for line in proc.stdout:
            log.write(line)
            log.flush()
            sys.stdout.write(prefix + line)
            sys.stdout.flush()
        log.close()

    threading.Thread(target=pump, daemon=True).start()
    return proc


def wait_http(url: str, procs: dict[str, subprocess.Popen], timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if any(p.poll() is not None for p in procs.values()):
            return False
        try:
            with urllib.request.urlopen(url, timeout=2):
                return True
        except (urllib.error.URLError, OSError):
            time.sleep(0.5)
    return False


def stop_groups(pids: dict[str, int], timeout: float = 10) -> None:
    running = {name: pid for name, pid in pids.items() if alive(pid)}
    for name, pid in running.items():
        say(f"останавливаю {name} (pgid {pid})")
        with contextlib.suppress(ProcessLookupError):
            os.killpg(pid, signal.SIGTERM)
    deadline = time.monotonic() + timeout
    while running and time.monotonic() < deadline:
        running = {n: p for n, p in running.items() if alive(p)}
        time.sleep(0.2)
    for name, pid in running.items():
        say(f"{name} не завершился за {timeout:.0f} с — SIGKILL")
        with contextlib.suppress(ProcessLookupError):
            os.killpg(pid, signal.SIGKILL)


# --- commands ------------------------------------------------------------------------------------


def _interrupt(*_: object) -> None:
    raise KeyboardInterrupt


def cmd_up(stand: Stand, args: argparse.Namespace) -> int:
    # Закрытый терминал или kill — то же, что Ctrl+C: стенд не должен остаться висеть.
    # SIGINT — явно: у фонового процесса шелла он мог быть унаследован как SIG_IGN.
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, _interrupt)
    state = stand.load_state()
    if state and any(alive(pid) for pid in state.get("pids", {}).values()):
        raise StandError(
            f"стенд уже запущен (api :{state.get('api_port')}) — "
            f"сначала `stand.py cleanup {stand.root.name}`"
        )
    try:
        stand.check_postgres()
    except StandError:
        if stand.created:
            remove_worktree(stand)
        raise
    created = stand.created or bool(state and state.get("created_worktree"))
    if state:
        say("остатки прошлого стенда — убираю")
        cleanup(stand, quiet=True, keep_worktree=True)

    state = {"root": str(stand.root), "db": stand.db, "pids": {}, "created_worktree": created}
    stand.save_state(state)  # с этого момента cleanup знает, что убирать
    procs: dict[str, subprocess.Popen] = {}
    try:
        settings = stand.copy_config()
        stand.copy_data()
        stand.copy_db(inputs=args.inputs)
        env = stand.env(notify=args.notify)

        say("миграции ветки на копию БД…")
        stand.check_revision()
        run(["uv", "run", "va", "db", "upgrade"], cwd=stand.root, env=env)

        frontend = stand.root / "frontend"
        if not (frontend / "node_modules").exists():
            say("npm ci (в worktree нет node_modules)…")
            run(["npm", "ci", "--no-audit", "--no-fund"], cwd=frontend)

        api_port = args.api_port or free_port(API_PORT_FROM)
        front_port = args.front_port or free_port(FRONT_PORT_FROM, {api_port})
        state.update(api_port=api_port, front_port=front_port, worker=args.worker)

        fg = not args.detach
        api_cmd = ["uv", "run", "va", "api", "--port", str(api_port)]
        if not args.no_reload:
            api_cmd.append("--reload")
        procs["api"] = spawn(stand, "api", api_cmd, stand.root, env, foreground=fg)
        front_cmd = ["npm", "run", "dev", "--", "--port", str(front_port), "--strictPort"]
        front_env = {
            **env,
            "VA_API_PROXY": f"http://127.0.0.1:{api_port}",
            # The IDE may have exhausted inotify watches; polling is slower but always works.
            "VITE_USE_POLLING": "1",
        }
        procs["front"] = spawn(stand, "front", front_cmd, frontend, front_env, foreground=fg)
        if args.worker:
            procs["worker"] = spawn(
                stand, "worker", ["uv", "run", "va", "worker"], stand.root, env, foreground=fg
            )
        state["pids"] = {name: p.pid for name, p in procs.items()}
        stand.save_state(state)

        if not wait_http(f"http://127.0.0.1:{api_port}/api/health", procs, timeout=90):
            dead = [n for n, p in procs.items() if p.poll() is not None]
            reason = ", ".join(dead) or "api не отвечает"
            # Без -d логи уже были в терминале; с -d — показываем хвосты, файлы удалит cleanup.
            raise StandError(
                f"стенд не поднялся ({reason})" + ("" if fg else "\n" + tail_logs(stand))
            )
        print_summary(stand, state, settings)

        if args.detach:
            script = Path(__file__).resolve()
            say(f"работает в фоне; убрать: python3 {script} cleanup {stand.root.name}")
            return 0

        say("Ctrl+C — остановить и убрать стенд")
        while True:
            for name, proc in list(procs.items()):
                if proc.poll() is not None:
                    say(f"! {name} завершился с кодом {proc.returncode}")
                    del procs[name]
            if not procs:
                raise StandError("все процессы стенда завершились")
            time.sleep(0.5)
    except KeyboardInterrupt:
        print()
        say("Ctrl+C — убираю стенд")
        cleanup(stand)
        return 130
    except BaseException:
        with contextlib.suppress(Exception):
            cleanup(stand, quiet=True)
        raise


def tail_logs(stand: Stand, lines: int = 20) -> str:
    out = []
    for log in sorted(stand.dir.glob("*.log")):
        text = log.read_text(encoding="utf-8", errors="replace").splitlines()[-lines:]
        out.append(f"--- {log.name}\n" + "\n".join(text))
    return "\n".join(out)


def print_summary(stand: Stand, state: dict, settings: Path) -> None:
    branch = git(stand.root, "rev-parse", "--abbrev-ref", "HEAD")
    print(
        f"""
  стенд   {stand.root.name} ({branch})
  фронт   http://127.0.0.1:{state["front_port"]}
  api     http://127.0.0.1:{state["api_port"]}
  воркер  {"запущен" if state["worker"] else "нет (флаг -w)"}
  БД      {stand.db} (копия va)
  конфиг  {settings}
  логи    {stand.dir}/*.log
""",
        flush=True,
    )


def remove_worktree(stand: Stand) -> None:
    """Только чистый worktree (игнорируемые .venv/node_modules не мешают); ветка остаётся."""
    try:
        run(["git", "-C", str(stand.main), "worktree", "remove", str(stand.root)], capture=True)
        say(f"worktree {stand.root} удалён (ветка осталась)")
    except StandError as exc:
        say(f"! worktree {stand.root} оставлен: {exc}")


def cleanup(stand: Stand, *, quiet: bool = False, keep_worktree: bool = False) -> None:
    state = stand.load_state() or {}
    stop_groups(state.get("pids", {}))
    with contextlib.suppress(StandError):
        if stand.db_exists():
            stand.drop_db()
            if not quiet:
                say(f"БД {stand.db} удалена")
    if stand.dir.exists():
        shutil.rmtree(stand.dir, ignore_errors=True)
        if not quiet:
            say(f"{stand.dir} удалён")
    if state.get("created_worktree") and not keep_worktree:
        remove_worktree(stand)


def cmd_cleanup(stand: Stand, _: argparse.Namespace) -> int:
    stand.check_postgres()
    cleanup(stand)
    say("готово")
    return 0


def supervisor(pid: int) -> int | None:
    """A foreground `stand.py up` that owns `pid`: it would drop the DB when its children die."""
    try:
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
        ppid = int(stat.rsplit(")", 1)[1].split()[1])
    except (OSError, ValueError, IndexError):
        return None
    if ppid <= 1:
        return None
    try:
        cmdline = Path(f"/proc/{ppid}/cmdline").read_bytes().replace(b"\0", b" ").decode()
    except OSError:
        return None
    return ppid if "stand.py" in cmdline and " up" in cmdline else None


def cmd_restart(stand: Stand, args: argparse.Namespace) -> int:
    """Processes only: the stand's DB and `.stand/` stay as they are (unlike `up`/`cleanup`)."""
    state = stand.load_state()
    if not state or not state.get("pids"):
        raise StandError(f"стенда в {stand.root} нет — подними: stand.py up -d {stand.root.name}")
    if not (stand.dir / "config" / "settings.yaml").exists():
        raise StandError(f"нет {stand.dir}/config — подними стенд заново (БД не трогаю)")
    stand.check_postgres()
    if not stand.db_exists():
        raise StandError(f"БД {stand.db} нет — без неё стенд не поднять (данные потеряны)")
    stand.check_revision()
    # A foreground `up` cleans up — and drops the DB — when its children exit: stop it first.
    for pid in state["pids"].values():
        if (sup := supervisor(pid)) is not None:
            say(f"останавливаю foreground-супервизор {sup} без cleanup (БД сохраняется)")
            with contextlib.suppress(ProcessLookupError):
                os.kill(sup, signal.SIGKILL)
    stop_groups(state["pids"])
    env = stand.env(notify=args.notify)
    env["WATCHFILES_FORCE_POLLING"] = "1"  # IDE may have used up the inotify watches
    say("миграции ветки на ту же БД…")
    run(["uv", "run", "va", "db", "upgrade"], cwd=stand.root, env=env)
    api_port, front_port = state["api_port"], state["front_port"]
    procs: dict[str, subprocess.Popen] = {}
    api_cmd = ["uv", "run", "va", "api", "--port", str(api_port)]
    if not args.no_reload:
        api_cmd.append("--reload")
    procs["api"] = spawn(stand, "api", api_cmd, stand.root, env, foreground=False)
    front_cmd = ["npm", "run", "dev", "--", "--port", str(front_port), "--strictPort"]
    front_env = {
        **env,
        "VA_API_PROXY": f"http://127.0.0.1:{api_port}",
        "VITE_USE_POLLING": "1",
    }
    procs["front"] = spawn(
        stand, "front", front_cmd, stand.root / "frontend", front_env, foreground=False
    )
    if state.get("worker"):
        procs["worker"] = spawn(
            stand, "worker", ["uv", "run", "va", "worker"], stand.root, env, foreground=False
        )
    state["pids"] = {name: proc.pid for name, proc in procs.items()}
    stand.save_state(state)
    if not wait_http(f"http://127.0.0.1:{api_port}/api/health", procs, timeout=90):
        raise StandError("api не поднялся\n" + tail_logs(stand))
    print_summary(stand, state, stand.dir / "config" / "settings.yaml")
    say("работает в фоне; БД и .stand не менялись")
    return 0


def print_status(stand: Stand, state: dict) -> None:
    branch = git(stand.root, "rev-parse", "--abbrev-ref", "HEAD")
    print(f"{stand.root.name} ({branch})")
    for name, pid in state.get("pids", {}).items():
        print(f"  {name:<6} pgid {pid:<8} {'работает' if alive(pid) else 'НЕ работает'}")
    if "api_port" in state:
        print(f"  фронт  http://127.0.0.1:{state['front_port']}")
        print(f"  api    http://127.0.0.1:{state['api_port']}")
    print(f"  БД     {state['db']}")


def cmd_status(stand: Stand | None, args: argparse.Namespace) -> int:
    """С именем — один стенд, без имени — все стенды репозитория."""
    if stand is not None:
        state = stand.load_state()
        if not state:
            say(f"стенда в {stand.root} нет")
            return 1
        print_status(stand, state)
        return 0
    main = main_checkout(Path.cwd())
    stands = [Stand(path, main) for path, _ in worktrees(main) if path.is_dir()]
    running = [(s, state) for s in stands if (state := s.load_state())]
    if not running:
        say("стендов нет")
        return 1
    for s, state in running:
        print_status(s, state)
    return 0


def cmd_logs(stand: Stand, args: argparse.Namespace) -> int:
    names = [args.service] if args.service else ["api", "front", "worker"]
    files = [str(stand.dir / f"{n}.log") for n in names if (stand.dir / f"{n}.log").exists()]
    if not files:
        say("логов нет")
        return 1
    follow = ["-F"] if args.follow else []
    with contextlib.suppress(KeyboardInterrupt):
        return subprocess.call(["tail", "-n", str(args.lines), *follow, *files])
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Стенд из ветки/worktree на копии dev-БД",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    sub = parser.add_subparsers(dest="command", required=True)
    target_help = "ветка, имя worktree или путь (по умолчанию — текущий worktree)"

    up = sub.add_parser("up", help="скопировать БД и поднять api + фронт")
    up.add_argument("target", nargs="?", help=target_help + "; нет worktree — будет создан")
    up.add_argument("-d", "--detach", action="store_true", help="в фоне, как docker compose -d")
    up.add_argument("-w", "--worker", action="store_true", help="запустить и воркер (сбор)")
    up.add_argument(
        "--notify",
        action="store_true",
        help="оставить TELEGRAM_BOT_TOKEN (по умолчанию уведомления выключены)",
    )
    up.add_argument(
        "--inputs",
        action="store_true",
        help="копировать и входные данные вакансий (vacancy_inputs, ~100 МБ; спека 028)",
    )
    up.add_argument("--no-reload", action="store_true", help="api без автоперезагрузки")
    up.add_argument("--api-port", type=int, help=f"порт api (по умолчанию от {API_PORT_FROM})")
    up.add_argument(
        "--front-port", type=int, help=f"порт фронта (по умолчанию от {FRONT_PORT_FROM})"
    )
    up.set_defaults(func=cmd_up)

    down = sub.add_parser(
        "cleanup",
        aliases=["down"],
        help="остановить процессы, удалить копию БД, .stand/ (и созданный worktree)",
    )
    down.add_argument("target", nargs="?", help=target_help)
    down.set_defaults(func=cmd_cleanup)
    restart = sub.add_parser(
        "restart",
        help="перезапустить процессы, сохранив копию БД и .stand/ (фоново)",
    )
    restart.add_argument("target", nargs="?", help=target_help)
    restart.add_argument("--no-reload", action="store_true", help="api без автоперезагрузки")
    restart.add_argument(
        "--notify",
        action="store_true",
        help="оставить TELEGRAM_BOT_TOKEN (по умолчанию уведомления выключены)",
    )
    restart.set_defaults(func=cmd_restart)
    status = sub.add_parser("status", help="что запущено (без имени — все стенды)")
    status.add_argument("target", nargs="?", help="ветка, имя worktree или путь")
    status.set_defaults(func=cmd_status)
    logs = sub.add_parser("logs", help="логи процессов стенда")
    logs.add_argument("target", nargs="?", help=target_help)
    logs.add_argument("-s", "--service", choices=["api", "front", "worker"])
    logs.add_argument("-f", "--follow", action="store_true")
    logs.add_argument("-n", "--lines", type=int, default=50)
    logs.set_defaults(func=cmd_logs)

    args = parser.parse_args()
    try:
        if args.func is cmd_status and args.target is None:
            return cmd_status(None, args)
        return args.func(Stand.resolve(args.target, create=args.func is cmd_up), args)
    except StandError as exc:
        say(f"✗ {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())

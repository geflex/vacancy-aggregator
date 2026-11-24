# 044 — План

- **Спека:** [spec.md](spec.md) (Approved)
- **Создано:** 2026-11-25

## 1. Модули и слои

| Слой | Изменение |
|---|---|
| `config/env.py` | `log_level` (`VA_LOG_LEVEL`), `log_dir_override` (`VA_LOG_DIR`), свойство `logs_dir` |
| `config/logs.py` (новый) | настройка корневого логгера: stdout + ротируемый файл роли; разбор уровня; идемпотентность; `reset_logging()` для тестов |
| `cli.py` | `_main` → `setup_logging()` вместо `basicConfig`; `-v` выставляет `VA_LOG_LEVEL=DEBUG`; `fetch` → роль `cli`; `api` → `VA_LOG_ROLE=api` и `log_config=None` |
| `api/app.py` | `create_app` настраивает журнал роли из `VA_LOG_ROLE` (дочерний процесс `--reload`) |
| `docker-compose.yml` | `logging.options` (`max-size`, `max-file`) в общем якоре `x-app` |
| `README.md` | переменные `VA_LOG_LEVEL`/`VA_LOG_DIR`, раздел про журнал, структура `data/` |
| `tests/test_log_files.py` (новый) | тесты настройки, уровней, ротации, ошибки каталога, `va fetch` → `cli.log` |

Новый модуль лежит в пакете `config` (нижний слой, разрешён всем) и зависит только от stdlib и
`config.env`; контракты `[tool.importlinter]` не меняются.

## 2. API модуля `config/logs.py`

```python
LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"
LOG_BACKUP_COUNT = 7
LOG_ROLES = ("api", "worker", "cli")
NOISY_LOGGERS = ("httpx", "telethon", "sqlalchemy.engine", "alembic")

def setup_logging(
    role: str | None = None,
    *,
    level: str | int | None = None,
    env: EnvSettings | None = None,
) -> Path | None
def reset_logging() -> None
```

Поведение `setup_logging`:

1. Уровень: явный `level` → `env.log_level` (`VA_LOG_LEVEL`) → `INFO`. Строка разбирается без
   учёта регистра через `logging.getLevelNamesMapping()`; неизвестная — `INFO` + предупреждение
   после установки консольного обработчика.
2. Консольный `StreamHandler` (stderr) с `LOG_FORMAT`; предыдущий наш обработчик заменяется, а не
   добавляется (идемпотентность). Признак — атрибут обработчика `_va_handler = "console"`.
3. Если роль задана и допустима (`api`/`worker`/`cli`, иначе — предупреждение и без файла):
   `mkdir -p` каталога `env.logs_dir`, `TimedRotatingFileHandler(<роль>.log, when="midnight",
   backupCount=7, encoding="utf-8", delay=True)`; тот же формат; признак `_va_handler = "file"`,
   роль — в `_va_role`. Обработчик с той же ролью повторно не добавляется, с другой — заменяется.
4. `OSError` при создании каталога/обработчика: предупреждение в stdout, `return None`, процесс
   продолжает работу.
5. Шумные логгеры из `NOISY_LOGGERS` → `WARNING` (перенос текущего поведения из `cli._main`).
6. Возвращает путь файла роли или `None`.

`reset_logging()` — снять и закрыть наши обработчики, вернуть корневой уровень `WARNING`.
Нужен тестам, чтобы файловые обработчики из одного теста не писали в `tmp_path` другого.

## 3. Точки вызова

- `cli._main`: при `-v` — `os.environ["VA_LOG_LEVEL"] = "DEBUG"` (наследуется дочерними
  процессами uvicorn); затем `setup_logging()` (роль пока неизвестна).
- `cli.fetch`: `setup_logging("cli", env=...)` перед `run_batch`; `env` — тот же, что в `_load`
  (если задан `--config`, каталог данных не меняется, но берём `get_env()`).
- `cli.api`: `os.environ.setdefault("VA_LOG_ROLE", "api")` до `uvicorn.run(...,
  log_config=None, ...)`. Файл роли открывает только процесс приложения — в `create_app`
  (см. ниже); родительский процесс `--reload` пишет лишь в stdout. Так в `api.log` всегда
  один писатель, и ротация не конфликтует.
- `api.app.create_app`: `role = os.environ.get("VA_LOG_ROLE")`; если задана —
  `setup_logging(role)` (дочерний процесс reload и обычный процесс без reload — при импорте
  фабрики). Прямой вызов `create_app` в тестах и сторонних инструментах ничего не пишет в файлы.
- `cli.worker`: `setup_logging("worker")` перед `asyncio.run` — воркер видит и ошибки запуска,
  и прогоны.

`va fetch` при ошибке до запуска (неверный источник) остаётся с сообщением в stderr; файл
создаётся при первой записи лога, как и у остальных ролей.

## 4. Docker

В `x-app`:

```yaml
logging:
  driver: json-file
  options:
    max-size: "50m"
    max-file: "5"
```

`api` и `worker` наследуют через `<<: *app`; `postgres` не трогаем (свой образ и логи).

## 5. Тесты

`tests/test_log_files.py` (без БД и сети):

1. роль `worker` → файл `logs/worker.log`, строка с уровнем/логгером/сообщением;
2. `VA_LOG_LEVEL=debug` (через `EnvSettings`) → строка DEBUG пишется;
3. неизвестный уровень → INFO и предупреждение, без исключения;
4. два вызова подряд → ровно один консольный и один файловый обработчик;
5. `doRollover()` → `worker.log.ГГГГ-ММ-ДД`, `backupCount == 7`, `when == "midnight"`;
6. каталог, занятый файлом (`logs` — файл) → `None`, без исключения;
7. `CliRunner` + подменённый `run_batch` → `va fetch` пишет в `cli.log`; `env`/`VA_DATA_DIR`
   указывают на `tmp_path`.
8. `setup_logging(None)` не создаёт файлов и не ломает уже установленный файловый обработчик.

Тесты используют `reset_logging()` в фикстуре; реальный `data/logs` не создаётся.

## 6. Живая проверка

1. `scripts/stand.py up -d -w` (API + воркер на копии БД), `curl /api/health`,
   `stand.py logs -s api` — в логах стенда видно настройку; в `.stand/data/logs/` появились
   `api.log` и `worker.log`.
2. `VA_DATA_DIR=.stand/data va fetch <источник>` — `cli.log` с ходом сбора.
3. `VA_LOG_LEVEL=DEBUG va worker` 10–15 секунд — в `worker.log` строки `DEBUG`.
4. `docker compose config` — `logging` у `api`/`worker`; после мёржа
   `docker compose up -d` → `data/logs/api.log`, `docker compose logs api` работают.

## 7. Риски

- **Два процесса на один файл.** Снят разделением по ролям (§2.1 спеки). Внутри `api` в режиме
  `--reload` файл пишет только дочерний процесс: в родителе роль не настраивается.
- **Шум access log.** API-опросы фронта дают много строк; суточная ротация ограничивает объём.
  Если станет мешать — отдельная задача (не менять `access_log` в этой работе).
- **Права в контейнере.** `data/` смонтирован с хоста и уже используется для сессий и бэкапов;
  `logs/` создаётся тем же пользователем, что и остальные файлы.
- **Тесты и глобальный логгер.** Обработчики глобальны: фикстура `reset_logging()` обязательна,
  иначе `tmp_path` одного теста останется в корневом логгере.

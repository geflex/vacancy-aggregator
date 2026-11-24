# 044 — Задачи

## Backend

- [x] T1. `config/env.py`: `VA_LOG_LEVEL`, `VA_LOG_DIR`, свойство `logs_dir` (spec §2.4)
- [x] T2. `config/logs.py`: `setup_logging`, разбор уровня, консоль и ротируемый файл роли,
  идемпотентность, ошибка каталога, шумные логгеры, `reset_logging` (spec §2.1–§2.3)
- [x] T3. `cli.py`: `_main` через `setup_logging`, `-v` → `VA_LOG_LEVEL=DEBUG` (spec §2.3)
- [x] T4. `cli.py`: `fetch` → роль `cli`, `worker` → роль `worker` (spec §3)
- [x] T5. `cli.py` + `api/app.py`: роль `api`, `uvicorn` через корневой логгер, настройка в
  фабрике приложения для `--reload` (spec §2.5)
- [x] T6. Тесты `tests/test_log_files.py` (spec §8)

## Развёртывание и документация

- [x] T7. `docker-compose.yml`: `max-size`/`max-file` для журнала Docker (spec §4)
- [x] T8. README: журнал, `VA_LOG_LEVEL`/`VA_LOG_DIR`, статус спек; реестр `specs/README.md`
- [x] T9. Спека → Implemented, запись в «Историю изменений»

## Проверки

- [x] T10. Гейты: `ruff check`, `ruff format`, `mypy`, `lint-imports`, `pytest`
- [x] T11. Живая проверка на стенде: `api.log`, `worker.log`, `cli.log`, DEBUG, ротация
  (`doRollover` в тесте); `docker compose config`

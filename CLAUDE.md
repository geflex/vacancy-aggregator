# CLAUDE.md

Личный агрегатор вакансий (hh.ru, talanto.work, hirify.me, rvc.global, Telegram) с React-фронтом.
Один пользователь, без авторизации.

## Процесс: Spec-Driven Development

- **Сначала спека, потом код.** Никакой реализации без спеки в статусе `Approved` в `specs/`.
- Порядок: `spec.md` → (закрыть открытые вопросы) → `plan.md` → `tasks.md` → код. См. `specs/README.md`.
- Если в ходе реализации спека оказывается неверной/неполной — сначала предложи правку спеки,
  согласуй, обнови её (с записью в «Историю изменений»), потом меняй код.
- Не расширяй скоуп за пределы спеки; идеи «на потом» записывай в открытые вопросы или новую спеку.
- Текущая спека: `specs/001-vacancy-aggregator/spec.md`.

## Ключевые инварианты (из спеки)

- Ручные правки метаданных (`manual_metadata`) **никогда** не перезаписываются сборщиком.
- Вакансия уникальна по `(source_id, external_id)`; повторный сбор — upsert, не дубль.
- Один TG-канал или один топик = отдельный источник со своей лентой.
- Дедупликация: ручная линковка + автолинковка (спека 004) только как **неподтверждённая** —
  подтверждает пользователь; отклонённые пары автоматически не линкуются снова.
- Настройки — `config/settings.yaml` (в git); секреты — только `.env` или `VA_DATA_DIR/secrets.yaml`
  (ключи LLM из UI, спека 015), никогда в YAML из `config/` и не в git.
- Коннекторы площадок не пишут в БД — возвращают нормализованные вакансии, merge делает общий слой.

## Стек и команды

- Python 3.13, менеджер — **uv** (не pip/poetry). Зависимости: `uv add <pkg>` / `uv add --dev <pkg>`.
- `uv sync` · `uv run ruff check .` · `uv run ruff format .` · `uv run mypy` · `uv run pytest`
- mypy проверяет только `src/` (настройки — `[tool.mypy]` в `pyproject.toml`), тесты пока нет.
- Pre-commit-хуки (`.pre-commit-config.yaml`): ruff check/format, mypy, `tsc -b` + oxlint для
  `frontend/`. Установка — `uv run pre-commit install`, прогон по всему — `uv run pre-commit run -a`.
- БД для разработки: `docker compose up -d postgres` (порт 5434), `uv run va db upgrade`.
  Новая миграция: `uv run va db revision -m "..."` (autogenerate) — всегда вычитывай результат:
  generated-колонки и выражения в `db/models.py` и миграциях должны совпадать.
- Рабочее приложение пользователя — docker-контейнер `api` (порт 8077, dev-БД): он сам выполняет
  `va db upgrade` при старте (`docker-compose.yml`). После мёрджа миграции достаточно пересобрать
  образ и перезапустить контейнер; поэтому не поднимай dev-БД миграцией из незамёрдженной ветки
  и не пересобирай из неё контейнер — живые проверки миграций делай на копии базы.
- Стенд ветки на копии dev-БД: `python3 scripts/stand.py up [-d] [-w] <ветка|worktree|путь>`,
  дальше `status`, `logs [-s api|front|worker]` и `cleanup <имя>`. Скрипт копирует `va` в
  `va_stand_<worktree>` и накатывает миграции ветки. Конфиг и `data/` копирует в `<worktree>/.stand/`.
  Поднимает API (порт от 8078) и Vite (порт от 5174); воркер — только с `-w`, уведомления в TG выключены.
  Так делай живые проверки ветки (UI, API, миграции). Из фоновой сессии запускай с `-d`
  и в конце обязательно `cleanup`.
- Тесты с маркером `db` поднимают свой Postgres через testcontainers; с `VA_TEST_DATABASE_URL`
  (напр. `postgresql+asyncpg://va:va@127.0.0.1:5434/postgres` — дев-Postgres) вместо контейнера
  создают временную базу на этом сервере и удаляют её после прогона. `live` (реальные сайты/TG)
  по умолчанию не запускаются (`pytest -m live`).
- Backend: FastAPI, SQLAlchemy 2, Alembic, PostgreSQL. Frontend: React + TS + Vite + Mantine 9 в `frontend/`
  (`npm run dev`, проверка: `npx tsc -b && npx oxlint`). Типы API в `frontend/src/api/types.ts` —
  вручную синхронизируй с `api/schemas.py`.
- API по умолчанию на `127.0.0.1:8077` (8000 занят другим проектом), Postgres — 5434.
- Коннекторы веб-площадок: Playwright, разбор — в чистых функциях, тесты на фикстурах
  `tests/fixtures/<platform>/`; живая проверка — `VA_CONFIG_PATH=<временный конфиг> va fetch <id> --record DIR`.
- Код backend — `src/vacancy_aggregator/`, тесты — `tests/`.

## Конвенции

- Перед коммитом: `ruff check`, `ruff format`, `mypy`, `pytest` должны проходить
  (всё, кроме `pytest`, проверяют pre-commit-хуки).
- Закрытые задачи отмечай в `specs/001-vacancy-aggregator/tasks.md`.
- Тесты коннекторов — на сохранённых фикстурах ответов площадок, без сетевых запросов.
- Коммиты небольшие, сообщение в повелительном наклонении на английском.
- Документация и спеки — на русском.

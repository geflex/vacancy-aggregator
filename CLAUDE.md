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
- Дедупликация только ручная: similarity лишь подсказывает кандидатов.
- Настройки — `config/settings.yaml` (в git); секреты — только `.env`, никогда в YAML/git.
- Коннекторы площадок не пишут в БД — возвращают нормализованные вакансии, merge делает общий слой.

## Стек и команды

- Python 3.13, менеджер — **uv** (не pip/poetry). Зависимости: `uv add <pkg>` / `uv add --dev <pkg>`.
- `uv sync` · `uv run ruff check .` · `uv run ruff format .` · `uv run pytest`
- БД для разработки: `docker compose up -d postgres` (порт 5434), `uv run va db upgrade`.
  Новая миграция: `uv run va db revision -m "..."` (autogenerate) — всегда вычитывай результат:
  generated-колонки и выражения в `db/models.py` и миграциях должны совпадать.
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

- Перед коммитом: `ruff check`, `ruff format`, `pytest` должны проходить.
- Закрытые задачи отмечай в `specs/001-vacancy-aggregator/tasks.md`.
- Тесты коннекторов — на сохранённых фикстурах ответов площадок, без сетевых запросов.
- Коммиты небольшие, сообщение в повелительном наклонении на английском.
- Документация и спеки — на русском.

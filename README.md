# Vacancy Aggregator

Личный агрегатор вакансий: периодически собирает вакансии по ключевым словам с
**hh.ru**, **talanto.work**, **hirify.me**, **rvc.global** и из **Telegram-каналов**
(включая отдельные топики форумов), хранит их с метаданными и показывает в веб-интерфейсе.

## Возможности (план MVP)

- Сбор по ключевым словам; джоба с настраиваемым расписанием, запуск по одному источнику или всех сразу.
- Метаданные площадки + ручное редактирование; ручные правки не перезаписываются при следующем сборе.
- React-фронт: лента по каждому источнику и общая лента с дедупликацией.
- Похожие вакансии (similarity по тексту с настраиваемым порогом) и ручная склейка дублей.
- Фильтры по метаданным и полнотекстовый поиск.
- Извлечение метаданных из текста (контакты, компания, регион, формат, английский, зарплата, теги).
- Уведомления о результатах прогонов через Telegram-бота.
- Настройки в `config/settings.yaml` с редактированием из UI. Запуск только локально.

Подробности — в [спецификации](specs/001-vacancy-aggregator/spec.md).

## Статус

🚧 В разработке, этап M0 (каркас) готов. Проект ведётся по SDD — см. [specs/README.md](specs/README.md),
задачи — [tasks.md](specs/001-vacancy-aggregator/tasks.md).

## Стек

- Backend: Python 3.13, [uv](https://docs.astral.sh/uv/), FastAPI, SQLAlchemy 2, Alembic
- БД: PostgreSQL (FTS, `pg_trgm`)
- Frontend: React + TypeScript + Vite
- Запуск: docker compose

## Разработка

```bash
cp .env.example .env            # секреты и DATABASE_URL
uv sync                         # зависимости и .venv
docker compose up -d postgres   # Postgres на 127.0.0.1:5434 (VA_PG_PORT)
uv run va db upgrade            # миграции
uv run va config check          # проверить config/settings.yaml

uv run ruff check . && uv run ruff format .
uv run pytest                   # тесты с БД поднимают свой Postgres через testcontainers (нужен Docker)
```

## Структура

```
specs/                          # спецификации (SDD)
config/settings.yaml            # настройки (в git, без секретов)
src/vacancy_aggregator/
  config/                       # модели и загрузка settings.yaml, .env
  db/                           # SQLAlchemy-модели, migrations/ (Alembic)
  cli.py                        # команда va
tests/
frontend/                       # React-приложение (этап M5)
```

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

MVP реализован (этапы M0–M5), см. [tasks.md](specs/001-vacancy-aggregator/tasks.md).
Проект ведётся по SDD — см. [specs/README.md](specs/README.md).

## Стек

- Backend: Python 3.13, [uv](https://docs.astral.sh/uv/), FastAPI, SQLAlchemy 2, Alembic, Playwright, Telethon
- БД: PostgreSQL (FTS, `pg_trgm`, MinHash LSH для похожих)
- Frontend: React + TypeScript + Vite + Mantine
- Запуск: docker compose, только локально

## Первый запуск

```bash
cp .env.example .env          # TELEGRAM_API_ID/HASH, TELEGRAM_BOT_TOKEN, опционально HH_PROXY_URL
# отредактируйте config/settings.yaml: ключевые слова и источники (или потом в UI)

docker compose up -d postgres
uv sync && uv run va db upgrade
uv run va tg login            # QR-код в терминале (+ пароль 2FA); --phone — вход по коду
uv run va notify chat-id      # после /start боту → chat_id в settings.yaml (notifications)

docker compose up -d --build  # postgres + api + worker
open http://127.0.0.1:8077
```

hh.ru недоступен с не-российских IP: нужен системный VPN для `hh.ru` или `HH_PROXY_URL`.

## Команды

| Команда | Что делает |
|---|---|
| `va fetch <id>` / `--platform hh` / `--all` | Собрать источник(и) сейчас (`--headed`, `--trace`, `--record DIR` для отладки) |
| `va worker` | Расписание, очередь запусков из UI, перезагрузка `settings.yaml` |
| `va api` | HTTP API + собранный фронт на `127.0.0.1:8077` |
| `va config check` | Проверить `settings.yaml` |
| `va extract [--source id]` | Перезапустить извлечение метаданных для сохранённых вакансий |
| `va tg login [--phone]` | Вход в Telegram-аккаунт по QR-коду (или по телефону и коду) |
| `va notify test` / `chat-id` | Тестовое уведомление / узнать chat_id |
| `va db upgrade` / `downgrade <рев>` | Миграции (перед ними — бэкап базы) |
| `va db backup` / `backups` / `restore <файл>` | Бэкап вручную / список / восстановление |

### Бэкапы

Перед любой миграцией базы (`va db upgrade`/`downgrade`, перенос данных при старте API) делается
полный `pg_dump` в `data/backups/va-<время>-<причина>.dump` (спека 019). Если базе нечего
применять, бэкапа нет. Хранятся 10 последних автоматических, ручные (`va db backup`) не удаляются.
Если бэкап не получился, миграция не выполняется и API не стартует. `VA_DB_BACKUP=0` выключает
бэкапы (так в тестах и на стенде).

Восстановление (база `va` пересоздаётся; перед этим снимается бэкап текущего состояния):

```bash
docker compose stop api worker
docker compose run --rm api va db backups
docker compose run --rm api va db restore data/backups/va-20261104-203103-startup.dump
docker compose up -d
```

## Разработка

```bash
docker compose up -d postgres         # 127.0.0.1:5434
uv run va api --reload                # 127.0.0.1:8077
cd frontend && npm install && npm run dev   # 127.0.0.1:5173, проксирует /api

uv run ruff check . && uv run ruff format .
uv run pytest                         # тесты с БД поднимают свой Postgres (testcontainers, нужен Docker)
cd frontend && npx tsc -b && npx oxlint
```

### Стенд из ветки

`scripts/stand.py` поднимает ветку (worktree) на **копии** dev-БД: основная база `va` и `data/`
не трогаются. Скрипт на stdlib, поэтому его можно запускать из корня для веток, где его ещё нет:

```bash
python3 scripts/stand.py up <ветка|worktree|путь>      # Ctrl+C — остановить и убрать всё
python3 scripts/stand.py up -d -w <ветка>              # в фоне и с воркером
python3 scripts/stand.py status                        # все стенды
python3 scripts/stand.py logs -f [-s api|front|worker] <ветка>
python3 scripts/stand.py cleanup <ветка>
```

Цель задаётся именем ветки, именем каталога в `.claude/worktrees/` или путём. Без имени берётся
текущий worktree. Если у ветки нет worktree, `up` создаёт его в `.claude/worktrees/<ветка>`,
а `cleanup` удаляет (только чистый, сама ветка остаётся). Ветку, которая отстаёт от main
по миграциям, поднять нельзя: в копии базы стоит ревизия, которой в ветке нет. Сначала влейте в неё main.

`up` копирует `va` → `va_stand_<worktree>` и накатывает миграции ветки. Конфиг ветки кладётся в
`.stand/config`, а файлы, которые ветка не меняла, берутся из рабочей копии main (так личные
источники совпадают с базой). Из `data/` копируются `secrets.yaml`, Telegram-сессия, `uploads`
и `cv-cache`. Затем стартуют `va api --reload` (порт от 8078) и Vite (порт от 5174).
У воркера стенда уведомления выключены (`--notify` их включает). `cleanup` останавливает
процессы, удаляет копию БД и `.stand/`.

## Структура

```
specs/                     # спецификации (SDD): spec, research, plan, tasks
config/settings.yaml       # настройки (в git, без секретов)
src/vacancy_aggregator/
  config/                  # модели settings.yaml, загрузка/сохранение с комментариями, .env
  db/                      # SQLAlchemy-модели, migrations/ (Alembic)
  connectors/              # hh, talanto, hirify, rvc (Playwright), telegram (Telethon)
  extract/                 # извлечение метаданных из текста (правила)
  matching/                # фильтр ключевых слов, язык поисковых запросов
  similarity/              # похожие вакансии (MinHash LSH + pg_trgm)
  domain/                  # слияние, группы дублей, удаление/исключения, лента
  runs/ scheduler/ notify/ # прогоны, воркер, уведомления
  api/                     # FastAPI
  cli.py                   # команда va
frontend/                  # React-приложение
tests/                     # pytest, фикстуры площадок в tests/fixtures/
```

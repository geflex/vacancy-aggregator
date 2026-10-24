# 001 — Задачи

Спека: [spec.md](spec.md) · План: [plan.md](plan.md). Номера в скобках — разделы плана (P) и спеки (S).

## M0. Каркас

- [x] T0.1 Зависимости backend и dev (P1); структура пакета (P2)
- [x] T0.2 Pydantic-модели `settings.yaml`, загрузка через ruamel, `config/settings.yaml` (P7, S9)
- [x] T0.3 `.env`-настройки (`pydantic-settings`), `.env.example` (P9)
- [x] T0.4 SQLAlchemy-модели всех таблиц (P3)
- [x] T0.5 Alembic + первая миграция (generated-колонки, GIN-индексы, `pg_trgm`) (P3)
- [x] T0.6 CLI `va`: `config check`, `db upgrade` (P2)
- [x] T0.7 `docker-compose.yml` с postgres (127.0.0.1), `Dockerfile` backend (P9)
- [x] T0.8 Тесты: валидация конфига; миграция на testcontainers + проверка `effective_metadata` (S5.2)

## M1. Ядро + Telegram

- [x] T1.1 Синхронизация `sources` с YAML (S9)
- [x] T1.2 Контракт коннектора, `NormalizedVacancy`, `RunContext` (P4.1)
- [x] T1.3 Keyword-фильтр в Postgres, фразы, `exclude_keywords` (P4.2, S4)
- [x] T1.4 Upsert по правилам merge, overrides не трогаются (P4.2, S5.3)
- [x] T1.5 Исключения: пропуск при сборе (S5.4)
- [x] T1.6 Пайплайн прогона: advisory lock, статусы, счётчики, курсор, `partial`/`failed` (P4.2)
- [x] T1.7 Разбор TG-ссылок, включая `t.me/c/<username>/<topic>` (S3.3)
- [x] T1.8 TG-коннектор: `va tg login`, сообщения, топики (General = 1), альбомы, правки, ошибки доступа (P4.5)
  - [ ] проверка на живом `belit_jobs` (нужен `va tg login`)
- [x] T1.9 Экстрактор: contacts, salary, work_format, english_level, location, company, tags (P4.6, S3.5)
- [ ] T1.10 Корпус фикстур TG-постов + тесты экстрактора (синтетический корпус есть, реальные посты — после входа в TG)
- [x] T1.11 `va fetch <id> | --platform | --all`, `va extract`

## M2. Веб-площадки (Playwright)

- [x] T2.1 Playwright-рантайм: браузер, контексты, прокси, `capture_json`, `scroll_until`, `paginate`, паузы, `--headed`, `--trace`, `--record` (P4.3)
- [x] T2.2 talanto: разведка в браузере, фикстуры, коннектор, маппинг полей
- [x] T2.3 hirify: то же
- [x] T2.4 rvc: то же
- [x] T2.5 hh: то же (через VPN/прокси), справочник `/areas`
- [x] T2.6 Распознавание ошибок: 451/403, капча, «0 карточек» (P4.3)
- [x] T2.7 Проверка VPN из docker для hh (P9)

## M3. Воркер и уведомления

- [x] T3.1 `va worker`: APScheduler, интервалы/cron, `default_schedule` (S6)
- [x] T3.2 Очередь ручных запусков: `runs.queued`, `LISTEN/NOTIFY` + опрос, `batch_id` (P6)
- [x] T3.3 Перезагрузка конфига через `watchfiles` (S9)
- [x] T3.4 Уведомления: сводка по batch, режимы, лимит 4096, `va notify test` (S6.1)
  - [ ] живая проверка отправки (нужен chat_id: `/start` боту → `va notify chat-id`)

## M4. API

- [x] T4.1 FastAPI-приложение, `va api`, санитизация HTML
- [x] T4.2 Парсер языка запросов → tsquery (P5.1, S8.2)
- [x] T4.3 Лента: фильтры, сортировки, курсор, дедупликация, «новое» (P5.2, P5.4)
- [x] T4.4 Фасеты
- [x] T4.5 Карточка, overrides (PATCH/DELETE), hidden
- [x] T4.6 Бенчмарк похожих на 100 тыс. + эндпоинт `similar` (P5.3) — триграммы 51 с → MinHash LSH 0,4 с
- [x] T4.7 Группы: link/unlink/canonical (S7)
- [x] T4.8 Удаление одной/массовое (`dry_run`), исключения: список и удаление записей (S5.4)
- [x] T4.9 Источники, запуск прогонов, история
- [x] T4.10 Настройки: GET/PUT с точечным мержем YAML, `/raw`, `/api/hh/areas` (P7)

## M5. Фронтенд

- [x] T5.1 Vite + React + TS + Mantine + React Query + Router, генерация типов API
- [x] T5.2 Сайдбар источников, общая лента и лента источника, бесконечный скролл
- [x] T5.3 Поиск и фильтры в URL
- [x] T5.4 Карточка: описание, метаданные с inline-редактированием, удаление
- [x] T5.5 Похожие и группа: link/unlink/canonical
- [x] T5.6 Источники и прогоны
- [x] T5.7 Настройки: форма + сырой YAML + исключённые
- [x] T5.8 Docker: `api`, `worker`, `frontend` в compose

## Приёмка

- [ ] Пройти критерии S12 (1–12), отметить результат здесь

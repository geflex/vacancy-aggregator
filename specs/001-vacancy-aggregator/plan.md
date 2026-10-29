# 001 — План реализации

- **Статус:** Approved (2026-10-23)
- **Спека:** [spec.md](spec.md) (Approved) · **Разведка:** [research.md](research.md)

## 1. Стек и зависимости

### Backend (`uv add`)

| Назначение | Библиотека | Почему |
|---|---|---|
| HTTP API | `fastapi`, `uvicorn[standard]` | зафиксировано в спеке |
| ORM / миграции | `sqlalchemy[asyncio]` 2.x, `asyncpg`, `alembic` | async-стек, JSONB/tsvector в Postgres |
| Модели / конфиг | `pydantic` v2, `pydantic-settings` | валидация `settings.yaml` и `.env` |
| YAML с комментариями | `ruamel.yaml` | round-trip: правки из UI не теряют комментарии (§8.5) |
| Планировщик | `apscheduler` 3.x (`AsyncIOScheduler`) | интервалы + cron, стабильная ветка |
| Слежение за конфигом | `watchfiles` | перезагрузка без рестарта (§9) |
| CLI | `typer` | команда `va` |
| Браузер | `playwright` (Chromium) | сбор с веб-площадок (§3.2) |
| Парсинг HTML | `selectolax` | быстрый разбор DOM из `page.content()` |
| Telegram (чтение) | `telethon` | MTProto, топики форумов |
| HTTP-клиент | `httpx` | Bot API для уведомлений, справочник `/areas` hh |
| Санитизация HTML | `nh3` | безопасный рендер описаний (§8.3) |

Dev: `pytest`, `pytest-asyncio`, `testcontainers[postgres]`, `ruff`, `mypy`.

### Frontend (`frontend/`)

React 19 + TypeScript + Vite, `@tanstack/react-query` (данные), `react-router` (ленты, карточка,
настройки), **Mantine** (таблицы, модалки подтверждения, мультиселекты, формы — ровно то, что
нужно для фильтров и настроек), CodeMirror (вкладка «сырой YAML» в настройках).
Типы API описаны вручную в `frontend/src/api/types.ts` (зеркало `api/schemas.py`):
`openapi-typescript` несовместим с TypeScript 6.

## 2. Структура пакета

```
src/vacancy_aggregator/
  config/        # pydantic-модели settings.yaml, загрузка/сохранение (ruamel), .env
  db/            # SQLAlchemy-модели, сессии, migrations/ (Alembic)
  domain/        # merge (§5.3), эффективные метаданные, группы, удаление/исключения
  matching/      # keyword-фильтр (§4), парсер языка запросов → tsquery (§8.2)
  extract/       # экстрактор метаданных из текста (§3.5)
  similarity/    # поиск похожих (§7)
  connectors/
    base.py      # интерфейс коннектора, NormalizedVacancy, Cursor
    browser.py   # общий Playwright-рантайм: браузер, контексты, прокси, скролл, перехват JSON
    hh.py  talanto.py  hirify.py  rvc.py
    telegram.py
  runs/          # оркестрация прогона: lock, коннектор → фильтр → экстракт → merge → счётчики
  scheduler/     # воркер: APScheduler, очередь ручных запусков, перезагрузка конфига
  notify/        # Telegram-бот: форматирование сводки, отправка
  api/           # FastAPI-роутеры
  cli.py         # va ...
tests/
  fixtures/<platform>/   # сохранённые HTML/JSON/сообщения
```

## 3. База данных

Postgres 17, расширение `pg_trgm`.

### Таблицы

- **sources** — `id text pk` (slug из YAML), `platform`, `name`, `config jsonb`, `enabled`,
  `cursor jsonb`, `last_run_at`, `last_run_status`. Синхронизируется с YAML при старте и при
  перезагрузке конфига (удалённые из YAML → `enabled=false`).
- **vacancies**
  - `id bigserial`, `source_id fk`, `external_id`, `unique(source_id, external_id)`;
  - `url`, `title`, `description_text`, `description_html`, `published_at`, `first_seen_at`,
    `last_seen_at`, `updated_at`, `is_archived`, `hidden`, `group_id fk null`;
  - `source_metadata jsonb`, `manual_metadata jsonb default '{}'`, `metadata_origin jsonb`
    (поле → `platform` | `extracted`), `raw jsonb`;
  - `effective_metadata jsonb GENERATED ALWAYS AS (source_metadata || manual_metadata) STORED`.
    Оператор `||` даёт ровно семантику §5.2: ключ из overrides побеждает, override `null` = явная
    очистка, удалённый ключ = возврат к значению площадки. Ручные `title`/`description_text`
    тоже лежат в `manual_metadata`; эффективные колонки — `effective_title`,
    `effective_description` (generated, `coalesce`).
  - `search_vector tsvector GENERATED` = `setweight(russian/english(title + company), 'A')
    || setweight(russian/english(description), 'B')`;
  - `similarity_text text GENERATED` = `lower(title || ' ' || left(description, 3000))`.
  - Generated-колонка в Postgres не может ссылаться на другую generated-колонку, поэтому в
    `search_vector` и `similarity_text` выражения эффективных значений повторяются
    (`coalesce(manual_metadata->>'title', title)` и т.п.). Все функции в них IMMUTABLE:
    `to_tsvector` с явной конфигурацией, `lower`, `left`, `jsonb ||`; `unaccent` не используем —
    он не IMMUTABLE.
  - Индексы: GIN `search_vector`, GIN `effective_metadata jsonb_path_ops`, GIN `similarity_text
    gin_trgm_ops`, btree `(source_id, published_at desc, id desc)`, `(published_at desc, id desc)`.
- **vacancy_groups** — `id`, `canonical_vacancy_id`, `created_at`.
- **exclusions** — `id`, `source_id`, `external_id` unique, `title`, `company`, `url`, `deleted_at` (§5.4).
- **runs** — `id`, `source_id`, `batch_id uuid`, `trigger`, `status` (`queued|running|success|partial|failed`),
  `requested_at`, `started_at`, `finished_at`, счётчики, `error`, `notify bool`.
- **feed_views** — `feed_key` (`all` | `source:<id>`), `last_viewed_at` — для пометки «новое».

Миграции — Alembic, первая миграция создаёт всё сразу. Generated-колонки и GIN-индексы пишутся
в миграции вручную (`op.execute`), т.к. автогенерация их не покрывает.

## 4. Сбор

### 4.1 Контракт коннектора

```python
class Connector(Protocol):
    platform: ClassVar[str]

    async def fetch(
        self, source: SourceConfig, keywords: Keywords, cursor: Cursor | None, ctx: RunContext
    ) -> AsyncIterator[NormalizedVacancy]: ...
```

`RunContext` даёт браузер, логгер, `known(external_id) -> bool` (уже есть в БД или в исключениях —
для ранней остановки скролла) и `set_cursor()`. Коннектор не трогает БД (инвариант CLAUDE.md).

### 4.2 Пайплайн прогона (`runs/`)

1. Взять `pg_try_advisory_lock(hash(source_id))`; не удалось → «уже выполняется».
2. `run.status = running`.
3. Для каждой `NormalizedVacancy` из коннектора:
   1. пропустить, если `(source_id, external_id)` в `exclusions`;
   2. keyword-фильтр (§4 спеки) — выполняется **в Postgres** (`to_tsvector(...) @@ query`) батчами,
      чтобы семантика словоформ совпадала с FTS в UI;
   3. экстрактор заполняет пустые поля `source_metadata` (`metadata_origin = extracted`);
   4. upsert `INSERT … ON CONFLICT (source_id, external_id) DO UPDATE` по правилам §5.3 —
      `manual_metadata` не входит в `SET` вообще.
4. Сохранить курсор, счётчики, статус. Исключение в одном элементе → `partial` (элемент
   пропускается, ошибка в логе); исключение коннектора целиком → `failed`.
5. По завершении всех прогонов `batch_id` → одно уведомление (§6).

### 4.3 Playwright-рантайм (`connectors/browser.py`)

- Один Chromium на процесс воркера (lazy-старт, закрытие после простоя N минут); на прогон —
  новый `BrowserContext` (свои cookies, `locale=ru-RU`, реалистичный UA, viewport).
- Прокси на уровне контекста: для hh — `HH_PROXY_URL`, если задан.
- Хелперы:
  - `capture_json(page, url_pattern)` — копит тела JSON-ответов, совпадающих с паттерном
    (`page.on("response")`). Это основной источник данных для списков с автоподгрузкой;
  - `scroll_until(page, stop)` — скроллит, пока не перестают появляться новые элементы,
    не сработал `stop()` (встретили известную вакансию / старше `max_age`) или не
    достигнут лимит итераций;
  - `paginate(url_template)` — для площадок с постраничной навигацией;
  - темп (spec §6.0): `Throttle` на прогон в `ContextVar` — пауза `request_delay`, удвоение на
    429/503 (с `Retry-After`), обрыв прогона после 3-го; блокировка картинок/шрифтов/медиа/трекеров
    через `context.route` (`block_resources`); таймауты, ретраи с backoff на навигацию.
- Ошибки, которые надо распознать и показать понятным текстом в уведомлении:
  451/403 hh («проверьте VPN/прокси для hh.ru»), капча/антибот-страница, пустая выдача из-за
  смены вёрстки («0 карточек — возможно, изменилась вёрстка»).
- Для отладки: `va fetch <id> --headed` (видимый браузер), `--trace` (Playwright trace в `data/traces/`).

### 4.4 Коннекторы веб-площадок

Общая схема: выдача поиска по каждому ключевому слову → список карточек (из перехваченного JSON
или DOM) → ранняя остановка на известных → открытие страницы каждой новой вакансии → полное
описание и метаданные. Точные селекторы и эндпоинты фиксируются в первой задаче по каждой
площадке (запись фикстур), ниже — что уже известно из разведки.

| Площадка | Выдача | Карточка вакансии | Известно |
|---|---|---|---|
| **hh** | `hh.ru/search/vacancy?text=…&area=…&…` (параметры из `params` как есть), постраничная | `hh.ru/vacancy/{id}` | В HTML hh обычно есть встроенное состояние страницы (JSON) — предпочитаем его DOM-у. Проверка возможна только через VPN/прокси |
| **talanto** | `talanto.work/?q=…`, автоподгрузка → перехват `/api/jobs/?q=…&limit&offset` | `/jobs/{uuid}` (+ перехват `/api/jobs/{id}`) | Поля JSON: `title, company, location, remote_type, level, employment_type, salary_*, published_at, skills, is_locked`. Вакансии `is_locked` сохраняем с тем, что доступно |
| **hirify** | `hirify.me/?search=…`, листание `?page=N` / автоподгрузка | `/jobs/{id}-{slug}` | SSR Nuxt, карточки `a.vacancy-card-link`, блоки `vacancy-company`, `vacancy-meta`, `vacancy-tags` |
| **rvc** | `app.rvc.global/jobs` (+ тематические `/jobs/{slug}`), поиск — уточнить | `/jobs/...` | Next.js SSR; полнота описаний без логина — уточнить |

Маппинг полей площадки → нормализованные метаданные (§5.2) — в каждом коннекторе, всё остальное
уходит в `extra.<platform>.*` и `raw`.

### 4.5 Telegram (`connectors/telegram.py`)

- Telethon, сессия `data/telegram.session`; вход `va tg login` (интерактивно, телефон + код + 2FA).
- Разбор ссылок (§3.3) → `(entity, topic_id | None)`.
- Сообщения: `client.iter_messages(entity, min_id=cursor.last_id, reply_to=topic_id)`.
  **Нюанс:** топик `1` в форумах — это «General», его сообщения не имеют `reply_to_top_id`,
  поэтому для `topic_id == 1` читаем весь чат и оставляем сообщения **без** привязки к топику.
  Проверить на `belit_jobs` первым делом.
- Альбомы: склейка по `grouped_id`, `external_id` = id первого сообщения.
- Правки постов: каждый прогон дополнительно перечитывает окно последних `edit_window` (3 дня)
  и обновляет вакансии, у которых изменился `edit_date`.
- Нет доступа (`ChannelPrivateError`, `UserNotParticipantError`, `UsernameNotOccupiedError`,
  топик не найден) → `failed` с понятным текстом.
- `FloodWaitError` → ждать `e.seconds`, если ≤ 60 с; иначе `partial` с сохранением курсора.

### 4.6 Экстрактор (`extract/`)

Набор независимых правил `text → dict` по полям §3.5, объединяемых в один результат:
- `contacts`: регулярки `@username`, `t.me/…`, email, телефоны (RU/BY/KZ/международные), ссылки
  на формы (`forms.gle`, `docs.google.com/forms`), исключая username самого канала;
- `salary`: токенизатор чисел с `k/к/тыс`, диапазонов `2-3k`, валют (`$ € ₽ USD EUR RUB BYN
  KZT …`), периода (`/час`, `в месяц`, `в год`), `gross/net/на руки`;
- `work_format`, `english_level`, `seniority`: словари синонимов RU/EN;
- `location`: словарь стран/городов (RU/EN) + шаблоны «релокация в …», «офис в …»;
- `company`: шаблоны строк «Компания: …», «в компанию …», `#company`, первая строка вида
  «Компания — вакансия», хэштеги — слабое место, допустимо пустое значение;
- `tags`: хэштеги + словарь технологий (нормализованные имена).

Тесты — таблица «пост → ожидаемые поля» на 30–50 реальных постах из TG-источников
(`tests/fixtures/telegram/*.json`), метрика покрытия по полям выводится в отчёт теста.

## 5. Поиск и похожие

### 5.1 Язык запросов (`matching/query.py`)

Небольшой рекурсивный парсер: `OR` < `AND`/неявный AND < `NOT`/`-` < атомы (`слово`, `слово*`,
`"фраза"`, скобки). AST компилируется в SQL-выражение: каждый терм →
`(to_tsquery('russian', t) || to_tsquery('english', t))`, фраза → `phraseto_tsquery`, префикс →
`t:*`. Ошибка разбора → `422` с позицией ошибки. Ранжирование — `ts_rank_cd`.

### 5.2 Фильтры

Фильтры строятся по `effective_metadata`: скаляры — `->>`, массивы — `?|` / `@>`, диапазон
зарплаты — пересечение `[salary_from, salary_to]` с запрошенным. Фасеты (`/api/metadata/facets`) —
`jsonb_array_elements_text` + `count` по текущей выборке, с кэшем на 1 минуту.

### 5.3 Похожие (§7 спеки)

- Бенчмарк (2026-10-24, 100 тыс. синтетических вакансий по ~250 слов): поиск через `%` с GIN-индексом
  триграмм — **~51 с** на запрос (длинные тексты делят почти все триграммы, индекс не отсекает).
- Поэтому принят план B: кандидаты — **MinHash LSH** (`similarity/minhash.py`: множества слов,
  64 перестановки, 32 бакета × 2), таблица `vacancy_lsh(vacancy_id, band, hash)` с индексом
  `(band, hash)`; бакеты пересчитываются при создании/изменении текста и при ручной правке
  заголовка/описания. Итоговая оценка — по-прежнему `pg_trgm similarity()` по `similarity_text`,
  только для ≤500 кандидатов, так что порог из настроек сохраняет смысл.
- Результат на тех же данных: **~0,4 с** на запрос. Интерфейс `find_similar(vacancy_id, threshold,
  limit)` не изменился.

### 5.4 Ленты

- Общая лента с дедупликацией: вакансии без группы + canonical каждой группы
  (`WHERE group_id IS NULL OR id = groups.canonical_vacancy_id`), с подсчётом размера группы.
- Курсорная пагинация по `(sort_key, id)`.

## 6. Воркер, расписание, уведомления

- Процесс `va worker`: APScheduler с job на каждый включённый источник (интервал или cron).
- Ручные запуски из API: `INSERT runs (status='queued', batch_id)` + `NOTIFY runs`; воркер слушает
  `LISTEN runs` и раз в 10 с подстраховочно опрашивает таблицу. CLI `va fetch` выполняет прогон
  в своём процессе (без воркера), используя тот же пайплайн и тот же advisory lock.
- Параллелизм: до `worker.concurrency` (по умолчанию 2) источников одновременно; веб-площадки
  делят один браузер, Telegram — один клиент.
- Перезагрузка конфига: `watchfiles` следит за `config/settings.yaml` → валидация → пересборка
  джоб; невалидный файл → лог + уведомление, остаётся предыдущий конфиг.
- Срабатывания расписания в одну минуту объединяются в один `batch_id` (окно 60 с).
- `notify/`: шаблон сообщения в HTML-разметке Bot API, лимит 4096 символов (лишние строки —
  «и ещё N»), отправка через `httpx`, 3 ретрая; ошибка не влияет на статус прогона.

## 7. Настройки (`config/`)

- `Settings` — pydantic-модель полного YAML; у каждой площадки своя модель `params`
  (дискриминатор `platform`).
- Загрузка: `ruamel.yaml` (round-trip) → `Settings.model_validate`.
- Сохранение из UI: `PUT /api/settings` принимает JSON → валидация → **точечное** применение
  изменений к `CommentedMap` (рекурсивный merge с сохранением существующих узлов и комментариев,
  списки источников сопоставляются по `id`) → запись во временный файл → `os.replace`.
- Вкладка «сырой YAML»: `PUT /api/settings/raw` — текст целиком, та же валидация.
- `config/settings.yaml` — в git (по решению владельца), с комментариями, без секретов.

## 8. API и фронтенд

- API по таблице §11 спеки; OpenAPI → `frontend/src/api/schema.d.ts` (`npm run gen:api`).
- Страницы: `/` (общая лента), `/sources/:id` (лента источника), `/vacancies/:id` (карточка),
  `/sources` (источники и прогоны), `/settings` (настройки + исключённые).
- Фильтры и запрос — в query-параметрах URL; лента — `useInfiniteQuery`.
- Описания рендерятся из `description_html`, санитизированного на бэке (`nh3`).
- Собранный фронт раздаёт сам `va api` (SPA-фолбэк на `index.html`), отдельного
  frontend-контейнера нет; в разработке — `npm run dev` с прокси `/api`.
- Все удаления — через Mantine `modals.openConfirmModal` с числом затрагиваемых вакансий
  (массовое удаление сначала вызывает `dry_run`).

## 9. Docker и окружение

- `docker-compose.yml`: `postgres` (`127.0.0.1:5434`), `api` (`127.0.0.1:8077`, применяет миграции
  при старте и раздаёт фронт), `worker` (`shm_size: 1gb` для Chromium). Порты 5432/5433/8000
  на машине владельца заняты другими проектами.
- Один образ (multi-stage): сборка фронта на `node:22-alpine` + backend на
  `mcr.microsoft.com/playwright/python` (Chromium и системные зависимости уже внутри).
- Volumes: `./config:/app/config` (правки из UI попадают в репо), `./data:/app/data`
  (TG-сессия, trace-файлы), том для Postgres.
- `.env.example`: `DATABASE_URL`, `TELEGRAM_API_ID`, `TELEGRAM_API_HASH`, `TELEGRAM_BOT_TOKEN`,
  `HH_PROXY_URL` (опц.).
- **VPN из Docker проверен (2026-10-24):** контейнер `worker` получает 200 от hh.ru через системный
  VPN владельца, прокси не нужен. Если это изменится — `HH_PROXY_URL` на прокси VPN-клиента на
  хосте (`host.docker.internal`) или запуск воркера вне docker.
- Локальная разработка без docker: `docker compose up postgres`, `uv run va api`,
  `uv run va worker`, `npm run dev` (Vite проксирует `/api` на `127.0.0.1:8077`).

## 10. Тестирование

- Unit: парсер запросов, экстрактор, merge-правила, разбор TG-ссылок, мердж YAML с комментариями,
  форматирование уведомлений.
- Коннекторы: парсинг **сохранённых** HTML/JSON (`tests/fixtures/<platform>/`) без браузера и сети;
  фикстуры записываются командой `va fetch <id> --record`.
- Интеграционные (БД): `testcontainers` Postgres — upsert/overrides, FTS-словоформы, фильтры,
  похожие, группы, исключения.
- Live-смоук `@pytest.mark.live` (реальные сайты/TG), по умолчанию пропускается.
- Каждый критерий приёмки §12 спеки покрыт хотя бы одним тестом или чеклистом ручной проверки.

## 11. Этапы

| Этап | Содержание | Результат |
|---|---|---|
| **M0. Каркас** | зависимости, конфиг + `.env`, БД и миграция, `va` CLI, docker compose с postgres | `va config check`, `va db upgrade` |
| **M1. Ядро + Telegram** | пайплайн прогона, keyword-фильтр, merge/overrides, исключения, TG-коннектор, экстрактор | `va fetch tg-belit-jobs-1` |
| **M2. Веб-площадки** | Playwright-рантайм, коннекторы hh, talanto, hirify, rvc, фикстуры, проверка VPN из docker | `va fetch --all` |
| **M3. Воркер и уведомления** | расписание, очередь ручных запусков, перезагрузка конфига, бот | работает по расписанию, приходят сводки |
| **M4. API** | все эндпоинты, язык запросов, фильтры, фасеты, похожие, группы, удаление, настройки | OpenAPI |
| **M5. Фронтенд** | ленты, фильтры, карточка, похожие/склейка, источники/прогоны, настройки, исключённые | критерии §12 |

После утверждения плана — `tasks.md` с разбивкой по этапам.

## 12. Риски

| Риск | Что делаем |
|---|---|
| Смена вёрстки / API площадок | парсинг через перехваченный JSON, где возможно; тесты на фикстурах; «0 карточек» → предупреждение в уведомлении |
| Антибот / капча / блокировка IP | паузы, один контекст на прогон, `--headed` для ручной проверки; при капче — `failed` с понятным текстом |
| Условия использования площадок | риск принят владельцем (spec §3.2); держим низкую частоту запросов |
| hh недоступен из docker через VPN | проверка в M2, фоллбек — прокси или воркер вне docker |
| Медленный поиск похожих | бенчмарк в M4, план B — MinHash |
| Качество экстракции `company`/`location` | допускаем пустые значения + ручное заполнение; LLM — отдельная спека |

## 12. Правки 2026-10-27 (бэклог B1–B5, B7, B8)

- **Счётчики** — `GET /api/sources` уже отдаёт `total` (все вакансии источника); сайдбар: `всего · +новых`.
- **«Скрыть» в ленте** — хук `useSetHidden` (PATCH `/vacancies/{id}`), инвалидирует ленты и карточку.
- **Описание** — `VacancyDetail.platform_description_text`; редактор текста в карточке пишет override
  `description_text` (PATCH metadata уже переиндексирует похожие — `similarity_text` generated
  из эффективного текста).
- **Линковка по id** — поле в блоке «Похожие» (число или вставленная ссылка `/vacancies/<id>`),
  тот же `POST /links`; проверка существования и «уже в группе» — в `domain/groups.py`.
- **Источник `manual`** — служебная строка `sources` (`platform = manual`), создаётся при синхронизации
  с YAML; id `manual` в YAML запрещён. `POST /api/vacancies`: `external_id = uuid4`, введённое —
  в колонки и `source_metadata`. Для `manual` нет коннектора и прогонов (409), удаление — без
  записи в исключения.
- **Метаданные** — `fields.py`: `experience` → `experience_min` (`number`), `skills` — новый тип
  `skill_list` (`{name: str, min_years?: number ≥ 0, optional?: bool}`), `specialization` —
  `string_list` с подсказками `SPECIALIZATIONS`. Миграция `0003` переписывает `source_metadata`
  и `manual_metadata` (SQL на jsonb): опыт → нижняя граница (`0`, `1-3` → 1, `6+` → 6, `5+` → 5),
  строки навыков → `{name}`. Коннекторы отдают `experience_min` и `[{name}]` (общий хелпер в
  `connectors/base.py`). Фильтры: `experience_min`/`experience_max` (числовой диапазон),
  `specialization` (`?|`), `skills` — `jsonb_path_exists` по `$.skills[*].name`. Фасеты навыков —
  по `name`. Фронт: редактор `skill_list` в `MetadataTable` (навык + лет + «необязательный»),
  автокомплит специализации (справочник ∪ фасет).
- **Неизвестные ключи настроек** — `_Model` остаётся `extra="forbid"`; `parse_config` отделяет ошибки
  `extra_forbidden`, удаляет эти ключи из копии и валидирует повторно. `LoadedConfig.warnings`
  логируются api/воркером при загрузке и перезагрузке; `GET/PUT /api/settings` отдают `warnings`,
  UI показывает их над формой. Остальные ошибки — как раньше.

## 13. Правки 2026-10-29 (бэклог B27, B28, B31–B33, B35)

- **Порядок источников** — `ConfigStore.reorder_sources(ids)`: узлы `sources` из round-trip YAML
  переставляются по месту (позиции, занятые перечисленными id, заполняются в новом порядке;
  остальные не двигаются), комментарии едут вместе со своим узлом. Сайдбар — `@dnd-kit/core`
  (уже есть для доски): ручка у строки, группа платформы перетаскивается целиком; отправляется
  весь порядок настроенных источников, кэш `sources` обновляется оптимистично.
- **«Скрыть» с заметками** — `HideModal`, один `PATCH /vacancies/{id}` с `hidden` и `notes`.
- **Порядок полей** — порядок `FIELDS` в `fields.py`; UI (таблица метаданных, сравнение) берёт его
  из API.
- **Прокрутка карточки** — общий `SplitView` (вынесен со страницы источников), класс `vacancy-split`.
- **`salary_period: unit`** — `SALARY_PERIODS`, `_UNIT_RE` в экстракторе (проверяется раньше часа и
  года), подписи во фронте и уведомлениях.

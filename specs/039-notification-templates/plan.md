# 039 — План реализации

## 1. Backend

### 1.1 Конфиг (`config/models.py`)

- Удалить `NotificationEvent`, `NOTIFICATION_EVENTS`; `NotificationSettings.events` больше нет.
- Новые модели:
  - `NotificationRun`: `enabled: bool = True`, `manual: bool = True`.
  - `NotificationDigest`: `enabled: bool = False`, `schedule: Schedule = "0 9 * * *"`.
- `NotificationSettings`:
  - `enabled`, `chat_id` — как были;
  - `template: str = DEFAULT_TEMPLATE` (встроенный шаблон — константа в `notify/template.py`,
    чтобы не держать длинный текст в модели; импорт `notify` из `config` недопустим по слоям,
    поэтому константа лежит в отдельном нейтральном модуле `vacancy_aggregator/notify/template.py`
    либо в `config/defaults.py` — выбрать по `lint-imports`);
  - `run: NotificationRun`, `digest: NotificationDigest`;
  - `all_max_items`, `sets`, `dedupe_sets` — без изменений.
- Валидатор `template`: `jinja2.Environment().parse(...)` (только синтаксис; `jinja2` уже
  в зависимостях). Пустая строка — валидна и означает «не отправлять».
- Старые ключи (`events`, `mode`, `max_items`, `notify_manual_runs`) остаются неизвестными
  и дают предупреждение загрузчика (001 §9).

### 1.2 БД (миграция)

Новые таблицы:

- `run_vacancies`:
  - `id` PK;
  - `run_id` FK `runs.id` ON DELETE CASCADE;
  - `vacancy_id` FK `vacancies.id` ON DELETE SET NULL, nullable;
  - `title: str`, `url: str | None`, `company: str | None`, `salary: str | None`;
  - `published_at: datetime | None`, `first_seen_at: datetime | None`,
    `changed_at: datetime | None`;
  - `is_new`, `is_updated`, `is_returned`, `auto_linked`: bool;
  - `position`: int;
  - уникальность `(run_id, vacancy_id)`; индекс `(run_id, position)`.
- `notification_digest_state`:
  - `key` PK (`"digest"`);
  - `last_sent_at: datetime | None`.

Миграция: `uv run va db revision -m "add run vacancy lists and digest state"`, вычитать
autogenerate (nullable/FK/индексы), прогнать на копии БД.

### 1.3 Сбор (`runs/pipeline.py`)

- `RunResult`: добавить `updated_ids: list[int]`, `returned_ids: list[int]`;
  в `NewVacancy` — `auto_linked: bool` (или отдельный `RunItem`).
- В `_process_batch`:
  - при `created` — как сейчас, плюс `auto_linked=upserted.auto_linked`;
  - при `updated` — добавить `upserted.vacancy_id` в `updated_ids`;
  - при `upserted.returned` — добавить id в `returned_ids` (даже если вакансия ещё и `updated`).
- Снимок для строки: `title`/`url` из `item`, `company`/`salary` — из `extracted` +
  `item.metadata` (+ каноническое имя компании, как сейчас для новых; не делать лишний
  запрос на каждую обновлённую — батчить по компаниям, если просто); `published_at` —
  из `item`, `first_seen_at` — из вакансии/`now`, `changed_at` — `now` для
  обновлённых/вернувшихся, `first_seen_at` для новых.
- `position` — сквозной счётчик в порядке обработки; для вакансии с несколькими флагами
  берётся первое появление.
- После завершения прогона, в той же транзакции, что итоговые счётчики:
  сформировать строки `RunVacancy` из `result.new`, `updated_ids`, `returned_ids`;
  писать `insert(...).values(...)`.
- Прогоны `refresh`/`add_by_link` (`run.notify = false`) списки не пишут (или пишут, но
  контекст/дайджест их исключают; проще не писать).

### 1.4 Домен

- `domain/run_lists.py`:
  - `save_run_lists(session, result)` — если не в pipeline;
  - `run_vacancies(session, run_id) -> RunLists` — три списка для API/истории;
  - `batch_lists(session, run_ids) -> ...` — для уведомления;
  - `period_lists(session, since, until) -> ...` — прогоны + их списки для дайджеста.
- `domain/notification_context.py`:
  - `build_run_context(session, settings, results) -> Context` — батч: `runs` из `RunResult`
    (busy с `run_id=0` тоже), списки из `run_vacancies`, наборы через
    `notification_sets.set_summaries` по объединению новых id;
  - `build_digest_context(session, settings, since, until) -> Context` — прогоны периода
    (`finished_at > since`, `notify = true`, не `one_vacancy`), их списки, объединение,
    дедупликация `new > returned > updated`, `new_sets` по новым id;
  - модель элемента: `vacancy_id`, `kind`, `title`, `url`, `company`, `salary`, `source_id`,
    `source_name`, `auto_linked`, `reason`, `published_at`, `first_seen_at`, `changed_at`,
    `position`, `score` (только в наборах), `link` (безопасный HTML);
  - мэтч считается на ходу через `set_summaries`/`skill_match`; не хранится;
  - новые снимки, для которых текущая вакансия не найдена или не проходит правила ленты,
    уходят в `not_in_sets` с `reason`: `deleted` (нет в базе), `hidden` (позиция скрыта),
    `linked` (в группе, но не каноническая), `filtered` (прочие условия набора/видимости);
    в `new_sets` их нет. `updated`/`returned` — плоские списки событий, показываются
    независимо от видимости, только между собой дедуплицируются (`returned` важнее);
  - чтобы различить причины, контекстный сборщик одним запросом читает текущие вакансии
    без фильтра видимости и без дедупликации (`visibility=all`, `dedup=False`) и сверяет
    с `VacancyGroup.hidden`/`canonical_vacancy_id`;
  - `totals` (включая `auto_linked` и `not_in_sets`), `not_in_sets`, `warnings`, `errors`,
    `period_start`, `period_end`, `now`.
- `domain/notification_sets.py`:
  - сохранить `set_summaries`; `SetSummary` получает `items` — все вакансии после
    дедупликации, порядок по мэтчу, лимит контекста 500 — и `max_items`; лимит сообщения
    применяет шаблон (`|limit(s.max_items)` в дефолтном);
  - `max_items == 0` — набор пропускается целиком (без блока и без участия в `seen`);
  - `all_max_items == 0` — «Все» не добавляется.
- Удалить/оставить `RunResult.new` для совместимости тестов; новый контекст использует id.

### 1.5 Рендер (`notify/`)

- Новый `notify/template.py`:
  - `DEFAULT_TEMPLATE` (компактный, без строк источников);
  - `SYNTHETIC_CONTEXT` / `synthetic_context(kind)`;
  - `render(template, context) -> str`: `SandboxedEnvironment(autoescape=True,
    undefined=StrictUndefined)`, фильтры `fmt_dt`, `sort_by` (None в конец, `reverse`),
    `limit`, `visible_text` (strip HTML-тегов/сущностей);
  - `validate_template(template)` — `env.parse`, используется конфигом/роутом.
- `notify/telegram_bot.py`:
  - `notify_results(results, settings, env, sessionmaker=None)`:
    `run.enabled` + `manual` → `build_run_context` → `render` → пусто/ошибка → `False`;
    `split_message` → `send_message` частями;
  - `should_notify` упрощается до `enabled` + `run.enabled` + `manual` (пустоту решает рендер);
  - `split_message`: HTML-aware — стек открытых тегов, закрытие/переоткрытие на границе,
    длинная строка укорачивается; тесты на `<b>` через строки.
- `notify/digest.py`:
  - `run_digest(settings, env, sessionmaker=None)`:
    `enabled` + `digest.enabled`; `last_sent_at`; `build_digest_context`; `render`;
    пусто → сдвинуть `last_sent_at`; отправка → сдвинуть только при полном успехе;
  - ручной `va notify digest` в CLI (без сдвига при ошибке).
- `notify/telegram_bot.py` сохраняет `notify_text` для свободных сообщений.

### 1.6 Планировщик

- `scheduler/worker.py`:
  - `_plan_digest()`: если `notifications.enabled` и `digest.enabled` — `CronTrigger`
    (или `IntervalTrigger`) с id `digest`; иначе job нет;
  - `apply_schedules()` после источников добавляет дайджест; `remove_all_jobs` не должен
    его терять;
  - `_run_digest()` — `asyncio.create_task` / `_spawn` с защитой от наложения
    (in-process флаг), ошибки логируются;
  - дайджест не зависит от `collection.scheduled`.
- При reload конфига джоба пересоздаётся.

### 1.7 API

- Схемы (`api/schemas/notifications.py` или в `sources.py`):
  - `RunVacancyOut`, `RunVacanciesOut`;
  - `PreviewRequest` (`template: str`, `run_id: int | None`, `kind: Literal["run","digest"]`),
    `PreviewOut` (`text`, `error`);
  - `TestOut` (`sent`, `empty`, `error`).
- Роуты:
  - `GET /runs/{run_id}/vacancies` — `domain.run_lists.run_vacancies`; 404 на неизвестный прогон;
  - `POST /notifications/preview` — домен + `notify.template.render`; ошибки шаблона в `error`;
  - `POST /notifications/test` — то же + `send_message`; пусто → `empty: true`;
  - `GET /notifications/default-template` — константа.
- Роуты не импортируют `sqlalchemy`; сессия передаётся в домен.

## 2. Frontend

### 2.1 Настройки

- `components/NotificationsTab.tsx`:
  - «Telegram» — как сейчас;
  - «Шаблон»: `Textarea` (monospace, autosize), панель переменных (Popover/Accordion),
    «Сбросить к шаблону по умолчанию», выбор прогона (`useRuns`, опция «Синтетические данные»),
    `SegmentedControl` «Прогон/Дайджест», «Предпросмотр», «Отправить тест», панель результата
    (ошибка — `Alert`, текст — `Box` с рамкой/подложкой);
  - «Прогоны»: `enabled`, `manual`;
  - «Дайджест»: `enabled`, `schedule` (текстовое поле с подсказкой);
  - «Сводка по наборам»: как сейчас, в описании порога — «0 — не выводится».
- `api/types/notifications.ts` / `api/hooks` — типы и запросы preview/test/default.
- `lib/settings.ts`: `template` — строка, пустая не удаляется; `digest.schedule` — строка.

### 2.2 История прогонов

- `pages/SourcesPage.tsx` (`RunsTable`): клик/кнопка «Подробнее» открывает `Drawer`
  с `RunLists` (новые/обновлённые/вернувшиеся), загрузка через `useRunVacancies`.
- Элемент: заголовок-ссылка, компания, зарплата, badge «🔗 автослинк».
- Пустые разделы не показывать; «Списки не сохранены» для старых прогонов.

## 3. Конфиг репозитория

- `config/settings.yaml` — новая схема: `template`, `run`, `digest`, наборы.
- `README.md` — раздел уведомлений: шаблон, дайджест, тест.
- `specs/README.md` — реестр 039.
- `specs/038-notification-settings/spec.md` — запись в истории: «формат и events заменены
  039».

## 4. Тесты

- `tests/test_notify_template.py`: рендер, экранирование, `link`, пустой шаблон,
  `visible_text`, HTML-aware split, ошибки undefined, `sort_by` (None в конец, reverse),
  `limit`, полный `items` с лимитом в шаблоне.
- `tests/test_notify.py`: обновить под `should_notify`/рендер; пустой прогон молчит;
  `max_items: 0`.
- `tests/test_notification_context.py` (db): сохранение списков, `auto_linked`, дедупликация
  `new > returned > updated`, дайджест-период, первый период 24ч, удалённая новая вакансия —
  в `not_in_sets` (`deleted`), не в наборах, без процента; удалённая обновлённая —
  в `updated`; автослинкованная новая (в т. ч. со скрытой группой) — в `not_in_sets`
  (`linked`/`hidden`), не в наборах, `totals.auto_linked` учитывает её.
- `tests/test_run_lists_db.py` (db): новые/обновлённые/вернувшиеся строки, снимок,
  `is_*`, порядок.
- `tests/test_digest.py`: период, пустой рендер сдвигает, ошибка отправки не сдвигает,
  выключенный дайджест не планируется.
- API-тесты preview/test (если есть инфраструктура): 200, пусто, ошибка шаблона.
- Конфиг на временном файле: новый `template`/`digest`, старый `events` — warning.

## 5. Проверки

`uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run lint-imports &&
uv run pytest`; фронт — `cd frontend && npx tsc -b && npx oxlint`. Миграцию проверить
на копии dev-БД (`scripts/stand.py`), не на живой.

## 6. Риски

- **Объём истории**: строки на каждую вакансию каждого прогона. Для одного пользователя
  приемлемо; ретенция — отдельная задача.
- **Шаблон как код**: ошибки ловятся в предпросмотре/тесте, синтаксис — при сохранении;
  в бою ошибка логируется и сообщение пропускается.
- **Экранирование и разбиение**: HTML + autoescape; HTML-aware split.
- **Дайджест и пропуски**: состояние сдвигается только после успешного рендера/отправки;
  при сбое возможны дубли, но не потери.
- **Снимок компании**: каноническое имя может отличаться от текущего реестра; это снимок
  на момент прогона, что для истории корректно.

# 038 — План реализации

## 1. Backend

### 1.1 Конфиг (`config/models.py`)

- `NotificationEvent = Literal["summary", "manual", "warnings", "errors"]`.
- `NotificationSet` — `id: int` (≥1), `max_items: int` (0…50, по умолчанию 10).
- `NotificationSettings`:
  - `events: list[NotificationEvent]` (по умолчанию все четыре, без повторов);
  - `all_max_items: int` (0…50, по умолчанию 10);
  - `sets: list[NotificationSet]` (id уникальны);
  - `dedupe_sets: bool = True`;
  - `enabled`, `chat_id`, валидатор `chat_id` — как были.
  - `mode`, `max_items`, `notify_manual_runs` удаляются (старые ключи — предупреждение
    загрузчика, 001 §9).

### 1.2 Отбор по наборам — `domain/notification_sets.py`

Новый модуль домена (БД и правила ленты — здесь, не в `notify`):

- `SummaryItem(vacancy: NewVacancy, score: int | None)`,
  `SetSummary(name: str, count: int, items: list[SummaryItem])`.
- `async def set_summaries(session, settings, new: Sequence[NewVacancy]) -> list[SetSummary]`:
  - дедупликация `new` по id с сохранением порядка;
  - выбранные наборы читаются из `saved_filters` пачкой, порядок — из `settings.notifications.sets`;
  - для набора: `recheck.parse_saved_query` + `recheck.filters_of` (видимость, dedup, «мои навыки»,
    `rank_by`/`rank_document`), затем `feed.base_select(filters, Vacancy.id)` с
    `Vacancy.id.in_(new_ids)`; `QuerySyntaxError` и `None`-query пропускаются с warning;
  - счётчик — все подошедшие id до порога и дедупликации;
  - оценка — `skill_match.page_matches(session, matched, filters.mine, filters.match_floor)`;
    сортировка по убыванию оценки, `None` — в конец, при равенстве — порядок прогона;
  - дедупликация по `seen` (все подошедшие id предыдущих наборов), затем порог `max_items`;
  - встроенный «Все» — все новые id, оценка по профилю (`ranking_experience(..., None, None)`),
    `all_max_items`, всегда последним.
- Удалённый набор — warning и пропуск.

### 1.3 Сообщение — `notify/telegram_bot.py`

- `should_notify`: `manual` — разрешение для ручных/CLI-прогонов; `summary` — всегда;
  без `summary` — только при выбранных `warnings`/`errors` и их наличии.
- `format_message(results, cfg, summaries=())`:
  - строка источника; текст ошибки/предупреждения — только если выбран соответствующий пункт;
  - счётчики слинкованных/вернувшихся/языка — как раньше;
  - блоки наборов с процентом и `… и ещё N` / «Все подходящие вакансии показаны выше»;
  - без `summary` — отдельные блоки «Предупреждения»/«Ошибки».
- `split_message(text)` — разбиение по строкам до 4096 символов, длинная строка укорачивается.
- `notify_results(..., sessionmaker=None)`: при `summary` и наличии новых вакансий считает
  `set_summaries` (ошибки расчёта логируются, сводка без списков всё равно уходит), затем
  отправляет части.

### 1.4 Точки вызова

- `scheduler/batch.py` — передаёт `sessionmaker` в `notify_results` (или тот берёт
  `get_sessionmaker()`); API/CLI не меняются.

## 2. Конфиг репозитория

- `config/settings.yaml`: новые ключи, значения сохраняют текущие (`enabled`, `chat_id`,
  `all_max_items: 15`, `events: [summary, manual, warnings, errors]`, `dedupe_sets: true`,
  `sets: []`).
- `README.md` — при необходимости дополнить описание уведомлений.

## 3. Frontend

- `SettingsPage.tsx`: вкладка `notifications`, `/settings/notifications`, `editable`;
  карточка уведомлений убирается из «Основного».
- Новый `components/NotificationsTab.tsx`:
  - «Telegram»: включены + `chat_id`;
  - «Что присылать»: `MultiSelect` четырёх событий;
  - «Сводка по наборам фильтров»: `dedupe_sets`, сортируемый список (dnd-kit, как в
    `SourceGroups`), поля `max_items`, добавление из `useSavedFilters`, строка «Все» последней
    без ручки/удаления, удалённый набор — `#id — набор удалён`.
- `lib/settings.ts`: пустой список `notifications.events` не удаляется (как `keywords`).

## 4. Тесты

- `tests/test_notify.py`: новая логика `should_notify`, формат с наборами/процентами/дедупом,
  разбиение длинного сообщения, отсутствие блоков при снятых событиях.
- `tests/test_notification_sets_db.py` (`db`): новые вакансии и наборы с фильтрами; счётчик до
  дедупликации, порядок по совпадению навыков, «Все» последним, удалённый/битый набор.
- Конфиг-тест: новые ключи разбираются, старые дают warning (на своём временном файле).

## 5. Проверки

`uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run lint-imports &&
uv run pytest`, для фронта — `cd frontend && npx tsc -b && npx oxlint`.

## 6. Риски

- Стоимость запросов: несколько наборов → несколько запросов к ленте и оценок навыков; объём
  ограничен новыми вакансиями прогона (≤ `max_items_per_run`), приемлемо.
- Совместимость конфигов: старые ключи молча теряются после warning — значения переносятся в
  `config/settings.yaml` вручную (в репозитории — сразу).
- Дубли ошибок в сообщении: решено — детали только в строке источника при выбранном событии,
  без отдельных блоков при включённой сводке.

# 036 — План реализации

- **Спека:** [spec.md](spec.md)
- **Статус:** Draft
- **Создано:** 2026-11-23

## 1. Архитектура

### 1.1 Конфиг

- `config/models.py`:
  - новый `CollectionSettings`: `scheduled`, `recheck_interval`, `recheck_sets`, `archive_misses`;
  - `Settings.collection: CollectionSettings = CollectionSettings()`;
  - `SourceBase.archive_misses: int | None` (≥ 1);
  - удалить `WebSource.edit_window`, `WebSource.recheck_interval`, `TelegramSource.edit_window`,
    `TelegramSource.recheck_interval`, `Window`, `parse_window` и `_validate_window`
    (если `Window` больше нигде не используется).
- Старые ключи в YAML остаются неизвестными: загрузчик уже выдаёт предупреждения (001 §9).
- `config/settings.yaml` в ветке почистить от `edit_window` в источниках, чтобы рабочая копия
  не мигала предупреждениями; чужие правки пользователя не трогать.

### 1.2 Планировщик

- `scheduler/worker.py`: `_plan` возвращается сразу, если `not settings.collection.scheduled`;
  `_flush_scheduled` дополнительно фильтрует по флагу (на случай смены конфига между
  планированием и срабатыванием). `apply_schedules` при выключенном сборе оставляет 0 задач.
- Ручные запуски (`runs/queue.py`, API, CLI) не трогаются.

### 1.3 Перепроверка

- Вынести `FeedQuery` из `api/schemas/vacancies.py` в `domain/feed.py` (рядом с `FeedFilters`),
  в схемах — импорт/реэкспорт. Это нужно, чтобы domain/runs могли разобрать query сохранённого
  набора без импорта API.
- Новый `domain/recheck.py`:
  - `parse_saved_query(query: str) -> FeedQuery | None` — `parse_qsl`, повторяющиеся ключи в
    списки, игнор пагинации/сортировки; ошибки разбора — `None` + лог;
  - `due_by_sets(session, source_id, settings, now, limit) -> list[Vacancy]`:
    загрузить `SavedFilter` по `settings.collection.recheck_sets` (удалённые пропустить),
    для каждого query собрать `FeedFilters` (как `_ranked_filters`: `expired_on`, «мои навыки»,
    `match_floor`), получить id позиций через `feed.base_select(filters, VacancyGroup.id).distinct()`,
    затем вакансии источника вне архива с `checked_at` старше интервала, дольше не проверявшиеся
    первыми, `limit`;
  - ошибки поискового запроса (`QuerySyntaxError`) — лог и пропуск набора.
- `domain/hide_watch.py::due_hidden`: считать давность по `Vacancy.checked_at` (не по
  `VacancyInput.fetched_at`), правило `max_age` сохранить. Интервал и лимит передаются из
  общего `settings.collection.recheck_interval`.
- `runs/recheck.py` переименовать по смыслу в общую перепроверку (`recheck` / `recheck_vacancies`):
  - кандидаты: сначала `due_hidden` (приоритет 029), затем `due_by_sets` на остаток лимита;
    дедупликация по id;
  - один коннектор и один `RunContext` на прогон; паузы как раньше;
  - результат: `opened`, `updated`, `closed`, `returned`, `item_errors`, `error`.
- `runs/checks.py` (новый) — применение результата одной проверки:
  - `item` есть → `upsert_vacancy` (он сам ставит `checked_at`, сбрасывает `misses`, закрывает при
    `is_archived`); `revision` — `collect` с run_id;
  - `None`/`UnavailableError` → `misses += 1`, `checked_at = now`; при достижении порога —
    `record_closed`, `is_archived = true`, `misses = 0`;
  - `GoneError` → сразу `record_closed`, `is_archived = true`, `checked_at = now`;
  - порог: `source.archive_misses or settings.collection.archive_misses`.
- `runs/refresh.py` использует тот же помощник: промах ниже порога оставляет вакансию открытой,
  статус `success` + пояснение «вакансия недоступна (N из M)»; исключение `GoneError` — архив.
- `runs/pipeline.py`: убрать `visit_fn`/окно; `card_titles` — только для новых карточек; вызвать
  общую перепроверку после сбора (как раньше `recheck_hidden`).
- `domain/revisions.py`: удалить `visit()`; в `upsert_vacancy` при `item.is_archived` и живой
  вакансии создавать только `closed`-ревизию (не `collect`), после `save_inputs`, чтобы `gone_at`
  не сбросился. Для уже архивной — без ревизии.

### 1.4 Коннекторы

- `connectors/base.py`: `GoneError(ConnectorError)`; `Visit` сводится к `NEW`/`KNOWN`, `VisitFn`
  и `RunContext.visit_fn` удаляются.
- Все веб-коннекторы: убрать ветки `Visit.WINDOW`, `fresh` считать по новым карточкам.
- `open_start` в `human.py` возвращает `Response | None`; `fetch_one` каждого коннектора смотрит
  статус:
  - `404`/`410` и разбираемой страницы нет — `GoneError`;
  - `404`/`410` и страница разбирается в архивную вакансию — вернуть её с `is_archived=True`.
- Явные признаки архива:
  - hh — уже есть (`vacancy-archive-description`), добавить фикстуру архивной страницы;
  - talanto — научить `parse_detail` разбирать закрытую страницу (`h1` «Вакансия закрыта»,
    `is_active: false`, fixture `closed-d09db42f.html`), вернуть `is_archived=True`;
  - habr — `410` + fixture `archived.html` → архивная вакансия;
  - getmatch, hirehi — уже есть, покрыть фикстурами/тестами;
  - hirify — «Эта вакансия в архиве» → `is_archived=True`; снять фикстуру старой вакансии;
  - rvc — страница «Job no longer available» без описания вакансии и с текстом
    «The vacancy was closed or removed.» → `is_archived=True`; баннер «This posting may no longer
    be available.» архивом не считается (он есть и на живых старых вакансиях);
  - geekjob — живая разведка самой старой вакансии; при отсутствии маркера оставить промах/`410`.
- Telegram: убрать `edit_cutoff`; остановка на курсоре; удалённое сообщение → `None` (промах).

### 1.5 БД и API

- Миграция `0038`:
  - `vacancies.misses integer not null default 0`;
  - `vacancies.checked_at timestamptz null`;
  - backfill `checked_at = vacancy_inputs.fetched_at`.
- `db/models.py`: поля `misses`, `checked_at`; `_CONTENT_FIELDS` не трогать (это не контент
  площадки).
- API настроек отдаёт `collection` автоматически (`model_dump`); схемы не меняются, кроме
  `effective`/`document` на фронте.
- Типы фронта: `SettingsDocument.collection`, `SourceDocument.archive_misses`.

### 1.6 UI

- `SettingsPage.tsx`, `GeneralTab` → карточка «Сбор»:
  - `Switch` «Автоматический сбор по расписанию»;
  - `TextInput` «Интервал перепроверки»;
  - `NumberInput` «Считать архивом после, прогонов»;
  - `MultiSelect` «Перепроверять наборы» (данные из `useSavedFilters`, значения — id, подписи —
    имена); подсказка про кнопку «Наборы» в ленте.
- `SettingsForm.tsx`, `SourceForm`: убрать «Окно правок»/«Интервал перепроверки», добавить
  `NumberInput` «Считать архивом после, прогонов» (`archive_misses`, пусто — общее).
- `SourcesPage.tsx`: подпись «Автоматический сбор по расписанию выключен», если
  `collection.scheduled === false` (из `useSettings`).
- Согласованность полей: `size`/сетка как у соседних; новые подсказки — `HelpLabel`.

## 2. Порядок работ

1. Конфиг и планировщик (T1–T3).
2. Модель, миграция, `checked_at`/`misses` (T4).
3. Контракт `GoneError`, `Visit` (T5).
4. Архив в коннекторах + фикстуры (T6–T8).
5. Перепроверка: domain-выборка, общий runner, `runs/checks`, refresh (T9–T12).
6. Telegram и pipeline (T13–T14).
7. UI (T15).
8. Тесты и документация (T16–T18).

## 3. Тесты

- Конфиг: новые поля/дефолты, удалённые ключи — предупреждение, не ошибка; `archive_misses ≥ 1`.
- Воркер: при `scheduled: false` нет запланированных задач, ручной batch работает; включение
  восстанавливает.
- DB: миграция, backfill, `checked_at`/`misses`.
- Перепроверка (фейковый коннектор, `db`):
  - наборы → нужные вакансии, интервал, лимит, порядок, дедуп со скрытыми, архивные пропущены;
  - пустые наборы; скрытые по 029; `visibility=hidden`; match-фильтр;
  - порог 1/2/3, сброс успехом, `GoneError`, `UnavailableError`, ошибка коннектора;
  - per-source override;
  - ручное «Обновить» ниже порога.
- Коннекторы: архивные фикстуры hh/talanto/habr/getmatch/hirehi/hirify/rvc/geekjob; `404/410`.
- Pipeline: только новое; известные не открываются; `closed`-ревизия одна.
- Фронт: `npx tsc -b && npx oxlint`.

## 4. Живые проверки

- Самые старые вакансии каждой площадки из dev-базы (они заведомо закрыты): снять страницы в
  `tests/fixtures` для hirify/rvc/geekjob/hh/talanto/hirehi; для geekjob — определить признак.
- Стенд на копии dev-БД: `python3 scripts/stand.py up -d -w <worktree>`, проверить настройки,
  прогон с набором, архивацию после промахов; в конце `cleanup`.

## 5. Риски

- **Нагрузка**: набор может покрывать тысячи вакансий; спасают общий интервал и
  `max_items_per_run`, но первый прогон после включения будет долгим. В подсказке UI — честно
  написать. При необходимости лимит перепроверки можно вынести отдельно (не в этой спеке).
- **Дорогая выборка по наборам**: запрос с `base_select` на каждый набор; кэшировать id позиций
  в пределах прогона, не между прогонами. Ошибки поискового запроса не валят прогон.
- **`recheck_sets` по id**: восстановление БД из бэкапа сохраняет id; пересоздание базы — нет.
  UI показывает отсутствующие наборы, не падает.
- **Talanto**: закрытая страница может не давать всех полей; разбираем, что есть, остальное —
  сохранённые данные.
- **Старые ключи YAML**: предупреждения у пользователя до чистки файла — ожидаемо, описано.
- **Удаление `Visit.WINDOW`**: затронуты все веб-коннекторы и тесты окна; тесты окна заменяются
  тестами перепроверки.

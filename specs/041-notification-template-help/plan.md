# 041 — План реализации

## 1. Backend

### 1.1 Синтетические данные (`notify/template.py`)

- Добавить `SyntheticSample` (`StrEnum`): `full`, `many`, `failures`, `empty`;
  `DEFAULT_SAMPLE = SyntheticSample.full`.
- `synthetic_context(kind, sample=DEFAULT_SAMPLE) -> NotificationContext`:
  - `full` — успешный прогон + partial + failed; два набора (именованный и «Все»),
    обновлённые/вернувшиеся, `not_in_sets` со всеми четырьмя причинами, автослинковка;
    в вакансиях — `None` в каждом необязательном поле; `error`/`finished_at` у прогонов.
  - `many` — цикл на 50+ новых вакансий и большой список обновлённых/вернувшихся.
  - `failures` — только `warnings` и `errors`, остальные списки пусты, счётчики нулевые.
  - `empty` — пустой контекст, один успешный прогон с нулями, без сбоев.
  - Вспомогательные функции `_run` и расширенная `_vacancy` (дата/поля могут быть `None`).
- Сохранить сигнатуру по умолчанию так, чтобы старые вызовы без `sample` получали `full`.

### 1.2 API

- `api/schemas/notifications.py`: в `NotificationPreviewRequest` добавить
  `sample: SyntheticSample = SyntheticSample.full` (импорт из `notify.template` допустим
  по слоям `api → notify`).
- `api/routes/notifications.py`: `_context` передаёт `body.sample` в `synthetic_context`.

### 1.3 Шаблон по умолчанию (`config/templates.py`)

- Переписать `DEFAULT_TEMPLATE`:
  - первым блоком — подпись дайджеста по `kind == 'digest'`, вне условия наличия данных;
  - блоки обрезаны `{%-`/`-%}`; тихий прогон по-прежнему пуст;
  - содержимое прежнее (наборы, счётчики, автослинковка, `not_in_sets`, сбои).

## 2. Frontend

### 2.1 Пресеты (`lib/notificationTemplates.ts`)

- Переписать все три пресета с `{%-`/`-%}`.
- В каждый добавить первым блоком подпись «Дайджест вакансий» с периодом (как в шаблоне
  по умолчанию), независимо от данных.

### 2.2 Синтетические наборы (`lib/notificationSamples.ts`)

- `SYNTHETIC_SAMPLES`: `{value, label, hint}` для `full`, `many`, `failures`, `empty`.
- `value` синхронизирован с backend `SyntheticSample`.

### 2.3 Справка (`components/NotificationTemplateHelp.tsx`)

- `Modal` с `ScrollArea.Autosize`, заголовок «Переменные шаблона».
- Компоненты-таблицы переменных (`Table`): общие переменные, `Vacancy`, `SetBlock`,
  `RunInfo`, `Totals`.
- Разделы: порядок по умолчанию, `sort_by`/`limit`/`fmt_dt`, `{%-`/`-%}`, HTML,
  жирное правило пустого рендера.
- Кнопка `ActionIcon` с `IconHelp` рядом с `Title` «Шаблон»; открытие по клику.

### 2.4 `NotificationsTab.tsx`

- Заменить `runId` на `source` (`synthetic:<sample>` / `run:<id>`).
- Сгруппированный `Select`: синтетические наборы всегда, сохранённые прогоны — только
  для прогона; для дайджеста выбранный прогон сбрасывается на `synthetic:full`.
- В тело preview/test передавать `sample` и `run_id`.
- Убрать длинный перечень переменных из подписи, оставить короткое описание и кнопку справки.

### 2.5 Типы (`api/types/notifications.ts`)

- `SyntheticSample` union, поле `sample` в `NotificationPreviewRequest`.

## 3. Тесты

- `tests/test_notify_template.py`:
  - `full` содержит сбои, `None`-поля, причины `not_in_sets`, автослинковку;
  - `failures` рендерится в непустой текст (пресет «Только сбои» можно проверить);
  - `many` — 50+ новых;
  - `empty` — пустой рендер шаблона по умолчанию для прогона;
  - шаблон по умолчанию для дайджеста без данных выводит «Дайджест вакансий»,
    для прогона без данных — пуст.
- `tests/test_api.py`: preview с `sample`, неизвестный `sample` → 422.
- Проверить, что сохранённый прогон (`run_id`) по-прежнему игнорирует `sample`.

## 4. Документация и проверки

- README: дополнить раздел уведомлений/справки, если он упоминает переменные.
- Реестр `specs/README.md`: добавить 041.
- `ruff check`, `ruff format`, `mypy`, `lint-imports`, `pytest`;
  `npx tsc -b`, `npx oxlint`; живая проверка предпросмотра на стенде.

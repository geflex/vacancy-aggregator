# 043 — План

- **Спека:** [spec.md](spec.md) (Approved)
- **Создано:** 2026-11-24

## 1. Модули и слои

| Слой | Изменение |
|---|---|
| `fields.py` | `FieldSpec("remote_country", "string_list", "Страна удалёнки")` после `work_format` |
| `domain/remote_country.py` (новый) | чистые парсеры площадок, канонизация по реестру мест, `apply_remote_country` |
| `domain/vacancies.py` | вызов `apply_remote_country` в `upsert_vacancy` (с `item.raw`) и `reextract_one` (с `vacancy.raw`); константа в `extraction_version` |
| `domain/feed.py` | `FeedQuery.remote_country`, `FeedFilters.remote_country`, `LIST_FIELDS`, `MissingField`, `ExcludeField`, `ConfirmedField`, условие фильтра |
| `domain/facets.py` | `remote_country` в `FACET_FIELDS` (обычный плоский фасет) |
| `api/routes/meta.py` | подсказки `/metadata/fields`: страны и регионы реестра мест |
| `frontend/src/api/types/vacancies.ts` | `FeedFilters.remote_country` |
| `frontend/src/lib/filters.ts` | `LIST_KEYS`, `FIELD_KEYS['remote_country']` |
| `frontend/src/lib/filterBadges.ts` | «Страна удалёнки» в `LISTS` |
| `frontend/src/components/FiltersPanel.tsx` | мультиселект после «Формат» |
| `frontend/src/components/MetadataTable.tsx` | без отдельного кода: подсказки приходят из `/metadata/fields`, обычный `TagsInput` |

Схему БД не меняем: поле живёт в `source_metadata`/`manual_metadata`, как остальные метаданные.
Миграции нет. Слойный порядок (027): парсеры и канонизация — `domain/remote_country.py`; роуты
не ходят в БД.

## 2. Backend

### 2.1 Парсеры (`domain/remote_country.py`)

Чистые функции, принимающие `metadata`, `raw` и `PlaceRegistry`:

- `hirehi_values(metadata, raw)` — `raw["props"]["формат"]`, шаблон `удалённо по <X>`; просто
  `удалённо` → пусто.
- `hirify_values(metadata, raw)` — `hirify.work_format` (fallback `raw["fields"]["Формат работы"]`):
  для `remote (…)` разобрать скобки, отбросить `только`, разделить по `/`, `Global` → `Весь мир`.
- `rvc_values(metadata, raw, places)` — `rvc.work_arrangement` (fallback `raw["arrangement"]`):
  `Worldwide Remote` → `Весь мир`; `Remote In-Country`/`REMOTE_IN_COUNTRY` — места из `location`;
  `FULLY_REMOTE` → пусто.
- `talanto_values(metadata, places)` — если `remote` в `work_format`, места из `location` через
  `places.find`; город → страна, страна/регион — сам; `Global` → `Весь мир`.
- `getmatch_values(metadata)` — если `remote` и в `location` всемирный маркер → `Весь мир`.

`remote_values(metadata, raw, places)` выбирает парсер по признаку площадки в метаданных
(`hirehi.country`, `hirify.work_format`/`hirify.*`, `rvc.work_arrangement`, `talanto.meta`,
`getmatch.*`); hh и остальные — пусто.

`canonical(values, places)`:

1. обрезать, убрать пустые и повторы (key без учёта регистра/пробелов);
2. `global`/`globally` → `Весь мир`;
3. `places.canonical(value)`; город → `places.country_of`;
4. неизвестное — оставить как есть.

`apply_remote_country(metadata, origin, raw, places)` удаляет прежнее `remote_country` из
`source_metadata`/`metadata_origin` (перевывод из сохранённых данных), затем пишет
`metadata["remote_country"]` и `origin["remote_country"] = "platform"`, если список не пуст.

### 2.2 Точки вызова

- `upsert_vacancy` — после `build_source_metadata`, рядом с `apply_place`, с `item.raw`.
- `reextract_one` — после `build_source_metadata`, с `vacancy.raw`.
- `employer_metadata`/`stored_employer_metadata` (hide_reasons) — не нужно: поле не участвует в
  скрытии; не выводить, чтобы не плодить разные значения в сравнении скрытия.

`extraction_version` получает константу `_REMOTE_COUNTRY` (по образцу `_MANUAL_SKILLS`): один раз
после выката все вакансии переизвлекаются фоновым воркером, поле появляется у старых без
повторного скачивания.

### 2.3 Фильтр

`remote_country` — обычное списочное поле:

- `LIST_FIELDS`, `MissingField`, `ExcludeField`, `ConfirmedField` — да; `StrictField` — нет;
- в `_field_conditions` — в общий цикл `for key in ("work_format", "employment", …)` добавить
  `remote_country`;
- фасет — общий `jsonb_array_elements_text`, лимит `FACET_LIMIT` как у прочих полей.

### 2.4 Подсказки поля

`/metadata/fields`: для `remote_country` — `[c.name for c in places.countries] + [r.name for r в
places.regions]` (без городов). Редактор в карточке получает их как `values` и `TagsInput`.

## 3. Frontend

- `FiltersPanel`: `<MultiSelect {...listLabel('Страна удалёнки', 'remote_country', false)}
  {...listProps('remote_country', options(fv.remote_country))} searchable />` после «Формат».
- `filterBadges`: `['remote_country', 'Страна удалёнки', 'remote_country']`.
- `filters.ts`: ключ в `LIST_KEYS` и `FIELD_KEYS` (для «не задано»/«исключить»/«подтверждённые»
  и отбрасывания пустых режимов).
- Типы — только `FeedFilters.remote_country?: string[]`.
- Карточка — без изменений кода: строка появится из `/metadata/fields`, редактор `TagsInput`
  подхватит подсказки, `formatValue` покажет значения как есть.

## 4. Тесты

- `tests/test_remote_country.py` — чистые парсеры и канонизация на реальных форматах:
  hirehi 7178, hirify Global/CIS/Russia/Europe/список, rvc worldwide/in-country, talanto
  `Remote, США`/`Europe`/`Remote +1 + 4`, getmatch worldwide, hh — пусто, `РФ`→`Россия`,
  `Global`→`Весь мир`, город→страна, неизвестное сохраняется, ручной вызов не теряет порядок.
- `tests/test_api.py` — фасет `remote_country` и режимы фильтра («не задано», «исключить»,
  «только подтверждённые»); офисная вакансия в России не находится по стране удалёнки.
- `tests/test_api.py` (или DB-тест) — `upsert_vacancy` заполняет поле из `raw`, повторный upsert
  не дублирует; `reextract_one` добавляет поле старой вакансии; ручной override не перезаписан.

## 5. Риски

- **Разные написания стран** — канонизация через реестр; неизвестные значения видны в фильтре и
  лечатся синонимом (022 §4.3). `Global` не добавляем в реестр, чтобы не ловить слово в текстах.
- **Переизвлечение всех вакансий** — как при смене реестра (022 §3.3): батчи по 200, отдельные
  транзакции; на 5–6 тыс. вакансий это минуты воркера, без блокировки ленты.
- **Ошибочная трактовка `remote (Global)`+`Страна: Russia`** — решает формат, страна берётся из
  скобок; `location`/`place` не используются.
- **Производительность фильтра/фасета** — обычный JSONB-массив, как у `work_format`; отдельный
  индекс не нужен.

## 6. Порядок работ

1. Спека и план — коммит отдельно.
2. Backend: поле, парсеры, канонизация, версия извлечения, фильтр, фасет, подсказки.
3. Тесты backend.
4. Frontend: типы, фильтр, бейджи.
5. Гейты (`ruff`, `mypy`, `lint-imports`, `pytest`, `tsc -b`, `oxlint`), живая проверка на стенде
   ветки (лента, фильтр, карточка 7178 после переизвлечения), README и реестр спек.

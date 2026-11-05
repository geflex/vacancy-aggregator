# 022 — План

## 1. Реестр мест (backend)

Новый пакет `places/`:

- `registry.py` — чистый:
  - `City(name, synonyms)`, `Country(name, code, synonyms, cities)`, `Region(name, synonyms)`;
    `Place(name, kind, country)` — узел дерева (`kind`: `country` | `city` | `region`; `country` —
    имя страны у города).
  - `PlaceRegistry(countries, regions, ignore)`: внутри один `skills.registry.Registry` по всем
    узлам (имя + синонимы, те же правила сопоставления) и второй — по `ignore`.
    - `find(text)` — имена узлов в порядке первого упоминания;
    - `mentions(text)` — для подсветки (008 §4);
    - `node(name)`, `by_code(code)`, `canonical(name)` (значение целиком: имя/синоним → узел);
    - `reduce(names)` — «самые конкретные» (страна, у которой в списке есть свой город,
      отбрасывается; повторы — тоже);
    - `expand(name)` — для фильтра: страна → `[страна, её города]`, иначе `[name]`;
    - `is_ignored(text)` — строка состоит только из фрагментов `ignore` и разделителей;
    - `version` — хэш содержимого.
  - `derive_place(location, platform_countries, registry) -> (place, origin, unmatched)` — §3.1:
    находки по строкам локации → `reduce`; страна площадки добавляется, если ни её, ни её городов
    нет; `origin` — `extracted` | `platform` | None; `unmatched` — строки без находок (не из
    `ignore`) и неизвестные коды.
  - `parse_places(data)` — корни `countries`, `regions`, `ignore`; запись страны/города/региона
    разбирается через `skills.registry.parse_entry` (синонимы, регулярки), `code` — две латинские
    буквы, уникален; уникальность имён и синонимов — `check_unique` по всем узлам.
- `store.py` — `PlaceStore(RegistryStore)`: правки через `_edit(..., whole=True)` —
  `add_country/add_region/add_city(country)`, `update_node(name, …)` (у города — смена страны),
  `delete_node`, `set_ignore`, `add_synonym(name, synonym)`, `add_ignore(text)`. Переименование:
  старое имя добавляется в синонимы (§2.2).
- `config/env.py` — `places_path` (`VA_PLACES_PATH`, по умолчанию рядом с `settings.yaml`).
- `config/places.yaml` — начальное наполнение (§6).

## 2. Поле и вывод

- `domain/fields.py`: `FieldSpec("place", "string_list", "Локация")` сразу после `location`;
  подпись `location` → «Локация на площадке».
- `domain/vacancies.py`:
  - `apply_place(metadata, origin, manual, registry)` — после `build_source_metadata`:
    локация — `manual["location"]`, если ключ есть, иначе `metadata["location"]`; страны площадки —
    из служебных ключей (`PLATFORM_COUNTRY_KEYS = ("hh.country",)`); пишет/убирает
    `metadata["place"]` и `origin["place"]`.
  - вызывается в `upsert_vacancy` (с `existing.manual_metadata`) и `reextract_one`;
  - `extraction_version(skills, specializations, places)` — версия всех трёх словарей;
    `reextract_stale` и воркер (`_watch_skills`) — с геттером реестра мест.
- `api/routes/vacancies.py` `patch_metadata`: если в `set`/`reset` есть `location` — сразу
  `apply_place` для этой вакансии (§3.3); `place` валидируется как `string_list`.
- Экстрактор: `extract_location(text, places)` → `places.find(text)`; словарь `_LOCATIONS` из
  `extract/rules.py` удаляется (переезжает в `places.yaml`); `extract/mentions.py` — упоминания
  `location` и `place` из `places.mentions`.
- hh: `to_vacancy` кладёт `addressCountry` в `hh.country`.
- Слияние позиции (`domain/merge.py`): для `place` после `_union` — `current_places().reduce`.

## 3. Фильтр и фасеты

- `domain/feed.py`: `FeedFilters.location` → `place`; в `LIST_FIELDS`, `MissingField`,
  `ExcludeField`, `ConfirmedField` — `place` вместо `location`, в `StrictField` — нет. Условие:
  `_any_of(md("place"), "place", expanded)`, где `expanded` — объединение `registry.expand(v)`.
- `api/routes/vacancies.py` — параметр `place` вместо `location`.
- `api/routes/meta.py` — фасет `place`: вакансии × элементы `place` (Python, по реестру) →
  число **разных вакансий** у каждого узла, у страны — с её городами; узлы не из реестра — как
  есть. Вместо фасета `location`.
- `api/routes/saved_filters.py` — проверить, что параметры фильтра хранятся как есть (старый
  `location` просто отбросит фронт).

## 4. API реестра

`routes/places.py` (по образцу `specializations.py`):
- `GET /places` — `{countries: [{name, code, synonyms, vacancies, cities: [{name, synonyms,
  vacancies}]}], regions: [...], ignore, version, path, errors, stale, total}`; число вакансий —
  по `effective_metadata.place` (у страны — с городами).
- `POST /places` — `{kind, node, country?}`; `PUT /places/{name}` — `{node, country?}`;
  `DELETE /places/{name}`; `PUT /places/ignore`; всё с `version` (409/422 как у навыков).
  Переименование — ручные `place` у вакансий переписываются (`UPDATE` в той же транзакции).
- `POST /places/{name}/synonyms` (`{synonym}`) и `POST /places/ignore/add` (`{text}`) — действия
  «Нераспознанных».
- `GET /places/unmatched` — строки эффективного `location` вакансий без находок, сгруппированные
  по `key`, с самым частым написанием; плюс неизвестные коды `hh.country`.
- `/metadata/fields`: варианты `place` — имена узлов реестра.
- `deps.py`: `PlaceStoreDep`; `stale` в `/skills` и `/specializations` — по общей версии.

## 5. Frontend

- `api/types.ts`: `PlaceNode`, `PlacesOut`, `UnmatchedLocation`; `FeedFilters.place`, без
  `location`; `place` у вакансии позиции (схемы `PositionMember`/похожие — поле `place`).
- `api/hooks.ts`: `usePlaces` (опрос, пока `stale > 0`), `useUnmatchedLocations`, `useEditPlaces`.
- `lib/places.ts`: индекс реестра (имя → узел, страна города, синонимы), `formatPlaces(place,
  location, index)` — правило §4.2 (группы по стране, «; » между группами).
- `components/PlaceSelect.tsx` — `MultiSelect` с плоским списком «страна, её города (с отступом)»:
  свой `filter` (по именам и синонимам; совпавший город тянет свою страну), `renderOption`,
  города выбранной страны — `disabled`; используется в фильтре и в редакторе карточки.
- `FiltersPanel`: «Локация» — `PlaceSelect` с «не задано», «исключить», «только подтверждённые»,
  без «строго»; `lib/filters.ts`, `lib/filterBadges.ts` — `place` вместо `location`.
- `MetadataTable`: строка `place` — чипы по `formatPlaces`, под ними «на площадке: …»; редактор —
  `PlaceSelect`; строка `location` не показывается.
- `VacancyCard`, `VacancyPage` (шапка, список вакансий позиции / похожих) — `formatPlaces`.
- `components/PlacesTab.tsx` + `SettingsPage`: вкладка «Локации» (`/settings/places`) —
  таблица-дерево, диалоги страны/города/региона, `ignore`, «Нераспознанные» с меню действий.

## 6. Начальный реестр

По фрагментам локаций dev-базы на 2026-11-05 (405 разных, после разбиения по `,`, `/`, `()`):
все страны и регионы, города с ≥ 2 упоминаниями и города из словаря экстрактора; синонимы —
RU/EN-написания, встреченные в базе. Двухбуквенные коды в тексте не ищутся (штаты США `CA`, `GA`,
`IN`), кроме однозначных (`US`, `UK`, `UA`). Проверка — скрипт по всем локациям базы: доля строк с
находками и список нераспознанных.

## 7. Тесты

- `tests/test_places.py`: разбор и валидация (дубли, коды, регулярки), `find`/`reduce`/`expand`,
  `derive_place` на реальных строках (критерии 1, 2), `is_ignored`, seed-файл валиден и находит
  страну у ≥ 90% строк локации из списка фикстуры, правки store сохраняют комментарии,
  переименование кладёт старое имя в синонимы.
- `test_merge.py` — `place`: `[Польша]` + `[Варшава]` → `[Варшава]`, «объединено».
- `test_extract.py` — извлечение локации по реестру (критерий 9).
- `test_hh.py` — `hh.country`.
- db: вывод при сборе, ручная локация пересчитывает, ручной `place` не трогается переизвлечением;
  фильтр `place` (страна с городами, город, исключить, не задано, подтверждённые); фасет; API
  `/places` (правка, переименование с ручными значениями, `/unmatched`).

## 8. Риски

- Разовое полное переизвлечение базы после выкладки (версия словарей меняется), секунды.
- Ложные находки городов в TG-постах — проверка по текстам при наполнении.
- Сохранённые фильтры с `location` теряют это условие (принято в спеке).

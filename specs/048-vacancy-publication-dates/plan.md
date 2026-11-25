# 048 — План реализации

- **Спека:** [spec.md](spec.md) (Approved 2026-11-25)
- **Issue:** [#183](https://github.com/geflex/vacancy-aggregator/issues/183)
- **Ветка/worktree:** `183-vacancy-publication-dates`

## 1. Обзор

Работа делится на четыре слоя:

1. **Данные:** две колонки у вакансии, заполнение из истории ревизий, обновление при сборе.
2. **Запросы:** даты позиции (минимум/максимум по группе), сортировка и фильтры ленты.
3. **API:** `first_publication` / `last_publication` в элементах ленты и карточке; новые параметры.
4. **UI:** диапазон дат в ленте и карточке, два фильтра, сортировка, срок отклика, ссылка источника.

Даты позиции не денормализуются на `vacancy_groups`: группа меняется при линковке/отлинковке и
удалении, поэтому минимум/максимум считаются запросом по вакансиям группы (спека §3.3). Для
небольшой личной базы (несколько тысяч вакансий) это дешевле поддержки агрегата в актуальном
состоянии.

## 2. Данные и миграция

### 2.1 Модель

`src/vacancy_aggregator/db/models.py`, `Vacancy`:

- `first_published_at: Mapped[datetime | None]` — самая ранняя дата публикации, когда-либо
  виденная у вакансии;
- `last_published_at: Mapped[datetime | None]` — самая поздняя.

Обе — `DateTime(timezone=True)`, nullable. В `_CONTENT_FIELDS` их **не** добавлять: это
производные данные, они не должны делать вакансию «обновлённой» сами по себе.

### 2.2 Миграция

- `uv run va db revision -m "vacancy publication dates"` (autogenerate), затем вычитать файл.
- Добавить `op.add_column("vacancies", sa.Column("first_published_at", ...))` и аналогично
  `last_published_at` (autogenerate сделает это сам).
- После `add_column` — backfill одним `UPDATE`:

  ```sql
  UPDATE vacancies v
  SET first_published_at = d.first_at,
      last_published_at = d.last_at
  FROM (
      SELECT vv.id,
             LEAST(
                 vv.published_at,
                 (SELECT min(LEAST(
                             (r.changes->'published_at'->>'old')::timestamptz,
                             (r.changes->'published_at'->>'new')::timestamptz))
                  FROM vacancy_revisions r
                  WHERE r.vacancy_id = vv.id AND r.changes ? 'published_at')
             ) AS first_at,
             GREATEST(
                 vv.published_at,
                 (SELECT max(GREATEST(
                             (r.changes->'published_at'->>'old')::timestamptz,
                             (r.changes->'published_at'->>'new')::timestamptz))
                  FROM vacancy_revisions r
                  WHERE r.vacancy_id = vv.id AND r.changes ? 'published_at')
             ) AS last_at
      FROM vacancies vv
  ) d
  WHERE v.id = d.id;
  ```

  `LEAST`/`GREATEST` в PostgreSQL игнорируют `NULL`; значения ревизий — ISO-строки (`_json` в
  `domain/revisions.py`). Если дат нет, обе колонки остаются `NULL`.
- `downgrade` — `drop_column` в обратном порядке.
- Проверка миграции — **только на копии dev-БД** (не на рабочей): стенд
  `python3 scripts/stand.py up -d 183-vacancy-publication-dates`, затем SQL-сверка:
  - число вакансий с `published_at IS NOT NULL` не изменилось;
  - у нескольких вакансий с ревизией `published_at` `first_published_at` равен минимуму из
    истории, `last_published_at` — максимуму;
  - `first_published_at <= last_published_at`, если обе не `NULL`.
  После проверки — `python3 scripts/stand.py cleanup 183-vacancy-publication-dates`.

### 2.3 Обновление при сборе

Новый модуль `src/vacancy_aggregator/domain/publications.py`:

```python
def remember(vacancy: Vacancy, published_at: datetime | None) -> None:
    """Расширить диапазон дат вакансии новой датой площадки; NULL ничего не меняет."""
```

- `published_at is None` → ничего;
- иначе `first_published_at = min(старое или новое, новое)`,
  `last_published_at = max(старое или новое, новое)`.

В `domain/vacancies.py::upsert_vacancy`:

- новая вакансия: `first_published_at = last_published_at = item.published_at`;
- существующая: `publications.remember(existing, item.published_at)` до/после записи
  `new_values` — главное, чтобы `published_at` не сбрасывал диапазон.

`api/routes/vacancies/create.py` использует `upsert_vacancy`, отдельная правка не нужна.
Проверить остальные прямые создания `Vacancy(...)` в `src/` — их нет; тестовые фикстуры можно не
трогать (колонки nullable, запросы падают на `first_seen_at`).

### 2.4 Запросы дат позиции

В том же `domain/publications.py`:

- `GroupPublication` (dataclass): `first_at: datetime`, `first_source_id: str`,
  `last_at: datetime`, `last_source_id: str`.
- `first_published()` / `last_published()` — коррелированные скалярные подзапросы по
  `Vacancy` с алиасом члена группы:
  - для отображения/сортировки — `coalesce(min(first_published_at), min(first_seen_at))` и
    `coalesce(max(last_published_at), max(first_seen_at))`: дата обнаружения — только если у
    позиции нет ни одной даты площадки (spec §3.3);
  - для фильтров (§4.3) — **без** fallback: `min(first_published_at)` / `max(last_published_at)`.
- `first_missing()` / `last_missing()` — в группе нет ни одной даты (`NOT EXISTS` по вакансиям
  группы с непустым `first_published_at`/`last_published_at`).
- `async def group_publications(session, group_ids) -> dict[int, GroupPublication]` — один запрос
  по `vacancies` (group_id, source_id, id, обе даты, first_seen_at), минимум/максимум в Python.
  Сначала минимум/максимум по датам площадки; если их нет — по `first_seen_at`. При равенстве
  дат выбирается меньший `id`.

## 3. Лента: сортировка и фильтры

### 3.1 Сортировка

`domain/feed.py`:

- `Sort = Literal["published", "first_seen", "last_published", "relevance", "priority", "match"]`.
- `_sort_column("published")` → `publications.first_published()`;
  `_sort_column("last_published")` → `publications.last_published()`.
- `sort=first_seen`, `priority`, `relevance` — без изменений.
- В `match_select` равные оценки по-прежнему разрешаются датой публикации — теперь первой.
- Курсор `{k, id}` не меняется; `paged_select` уже умеет любой ключ `_sort_column`.
- `FeedPageQuery.sort` в `api/schemas/vacancies.py` — добавить `"last_published"`.

### 3.2 Фильтры

`FeedQuery` и `FeedFilters`:

- существующие `published_from/to` — первая публикация;
- новые `last_published_from/to` — последняя;
- `MissingField` — добавить `"last_published_at"`.

`_field_conditions`:

- `published_from/to` → условия на `publications.first_published()` **без fallback**;
- `last_published_from/to` → `publications.last_published()` без fallback;
- `missing=published_at` → `publications.first_missing()`;
- `missing=last_published_at` → `publications.last_missing()`.

`_is_missing` обрабатывает только поля метаданных; для публикаций добавить отдельные ветки в
`_field_conditions`, не ломая общий цикл `by_field`/`missing`.

Проверить, что «не задано» **заменяет** значение фильтра (как у других диапазонов), а не
складывается с ним.

### 3.3 API элемента ленты

`api/schemas/vacancies.py`:

```python
class PublicationRef(BaseModel):
    at: datetime
    source_id: str
    source_name: str
```

`VacancyItem` (и `VacancyDetail`, он наследует) — два поля:
`first_publication: PublicationRef`, `last_publication: PublicationRef`.
`published_at` остаётся датой самой вакансии.

`domain/vacancy_views.py::ItemContext` — добавить
`publications: dict[int, GroupPublication]`, заполнять в `item_context` через
`publications.group_publications(session, group_ids)`.

`api/routes/vacancies/_common.py::_items` — заполнять `first_publication`/`last_publication`
из `ctx.publications` и `sources` (имя источника уже есть).

## 4. Frontend

### 4.1 Типы и URL

`frontend/src/api/types/vacancies.ts`:

- `PublicationRef { at: string; source_id: string; source_name: string }`;
- `VacancyItem`: `first_publication`, `last_publication`;
- `FeedFilters`: `last_published_from?`, `last_published_to?`,
  `last_published_days_from?`, `last_published_days_to?`;
- `sort?: ... | 'last_published'`.

`frontend/src/lib/filters.ts`:

- разбор:
  - есть `last_published_*` → читать оба поля;
  - иначе есть `published_*` → первая публикация, последняя **не ограничена** (старый URL
    работает как раньше);
  - иначе → `last_published_days_from = defaultDays` (период по умолчанию), первая пустая.
- сериализация:
  - период по умолчанию (последняя = `defaultDays`) в URL не писать;
  - очистка последней — `last_published_from=all`;
  - очистка первой — `published_from=all` (как раньше);
  - относительный режим переводить в даты в `feedQuery` для обоих полей.
- `STRING_KEYS` / ручной разбор — добавить новые ключи.

`frontend/src/lib/filterBadges.ts`:

- бейдж «Первая публикация: …» (`field: 'published_at'`);
- бейдж «Последняя публикация: …» (`field: 'last_published_at'`, по умолчанию `defaultDays`);
- крестик очищает только своё поле и его режимы (`missing`).

### 4.2 Даты и подсказки

Новый `frontend/src/lib/publication.ts` (или расширить `lib/format.ts`):

- `relativeDay(at)` — до суток «3 часа назад» / «минуту назад» (как было до спеки 048), дальше
  «вчера», «N дней назад» по календарным дням;
- `publicationRange(first, last)` — одна дата, если тексты совпадают, иначе
  `«22 дня назад – сегодня»`;
- `publicationHint(first, last)` — строки
  `Первая публикация (hh.ru): 03.11.2026, 11:17` / `Последняя публикация (rvc): …`;
- `formatMoment(at)` — `DD.MM.YYYY, HH:mm` (как в примере спеки, не `D MMM`);
- `deadlineHint(d)` — `Откликнуться до: 04.12.2026, 23:59` (последний день включительно).

### 4.3 Карточка в ленте

`frontend/src/components/VacancyCard.tsx`:

- вместо `fromNow(v.published_at ?? v.first_seen_at)` — `publicationRange(v.first_publication.at,
  v.last_publication.at)` в `Tooltip multiline` с `publicationHint(...)`;
- `DeadlineSource` / `DeadlineBadge` — срок считается от `last_publication.at`;
- бейдж источника остаётся ссылкой в ленту источника;
- внешняя ссылка-иконка «Открыть оригинал» остаётся.

`frontend/src/lib/deadline.ts`:

- `deadlineOf` берёт `v.last_publication.at` (fallback `published_at ?? first_seen_at` для
  совместимости), день — в `timezone` настроек.

`domain/stats.py::expired_positions` уже берёт максимум по группе, но по
`coalesce(published_at, first_seen_at)` каждой вакансии. Привести к семантике спеки:
`last_published_at` группы, fallback `first_seen_at` — только если дат нет ни у одной вакансии
(иначе дубль без даты, найденный позже, продлевает срок). Покрыть тестом статистики.

`frontend/src/pages/BoardPage.tsx` — «опубликовано …» по `last_publication.at`.

### 4.4 Страница вакансии

`frontend/src/pages/VacancyPage.tsx`:

- строка дат:
  - источник — `Anchor href={v.url}` (новая вкладка), если `url` нет — текст;
  - иконка календаря + `publicationRange(...)`, `Tooltip` с
    `publicationHint(...) + «\n\nЭтот источник (name)\nопубликовано: …\nнайдено: …»`
    (свои `published_at` и `first_seen_at`);
  - `DeadlineText` — компактно: иконка часов + «ещё 9 дней» / «сегодня» /
    «просрочена 3 дня назад»; подсказка `deadlineHint`.
- убрать отдельную ссылку «Открыть оригинал» и лишний импорт иконки;
- «изменена работодателем …» оставить рядом.

`frontend/src/components/VacancyCard.tsx::DeadlineText` — переделать под компактный вид (или
сделать отдельный `DeadlineCompact` для страницы, чтобы не менять другие использования; сейчас
`DeadlineText` используется только на странице вакансии).

### 4.5 Фильтры и сортировка

`frontend/src/components/FiltersPanel.tsx`:

- сортировка: «По дате первой публикации» (`published`), «По дате последней публикации»
  (`last_published`); остальные пункты без изменений;
- два поля дат. Чтобы не дублировать разметку, вынести локальный компонент
  `DatePeriodField` (label, префикс ключей `published` / `last_published`, `missing`-поле,
  `datesChosen`), либо аккуратно продублировать текущий блок с двумя состояниями режима;
- у первого поля подпись «Первая публикация» (`published_at`), у второго — «Последняя
  публикация» (`last_published_at`); иконка режима и `DATES_HELP` — у обоих;
- «не задано» — у каждого своё (`withMissing`).

## 5. Документация

- `specs/001-vacancy-aggregator/spec.md` — правки §5.1, §8.1–§8.3 уже внесены.
- `specs/014-deadlines-goals/spec.md` — §3, §3.2 уже внесены.
- `README.md` — после реализации сверить: возможности (даты, фильтры, сортировка), структура
  спек (048 Implemented), миграции. Дополнить, если нужно.
- `specs/README.md` — статус 048 → Implemented в конце.

## 6. Тесты

### Backend

- `tests/test_publications.py` (новый, unit):
  - `remember` расширяет диапазон, `NULL` не сбрасывает, более ранняя дата меняет `first`, более
    поздняя — `last`;
  - `group_publications` выбирает минимум/максимум и источники, при равенстве — меньший `id`.
- `tests/test_api.py` (или новый `test_publication_api.py`):
  - `first_publication`/`last_publication` в ответе ленты и карточки;
  - `sort=published` по первой, `sort=last_published` по последней, курсор не теряет карточки;
  - `published_from` фильтрует первую, `last_published_from` — последнюю;
  - `missing=published_at` и `last_published_at`;
  - старый `sort=published` и `published_from` работают (регресс).
- `tests/test_api.py` — существующие тесты дат не ломать; при необходимости обновить ожидания
  порядка.
- Миграция — проверка на копии БД (см. §2.2), отдельным тестом не обязательна.

### Frontend

- `npx tsc -b` и `npx oxlint`.
- Ручная проверка в браузере на стенде:
  - лента: карточка группы 5515 показывает «03.11 – 24.11» (в относительном виде), подсказка с
    источниками;
  - сортировки «первая»/«последняя» меняют порядок;
  - старый URL `?published_from=…` и новый `?last_published_from=…`;
  - страница `/vacancies/3981`: компактная строка, подсказки, источник ведёт на hh.ru,
    «Открыть оригинал» отсутствует, срок отклика «ещё …» от последней публикации.
- Стенд поднимать только на копии БД, не трогать стенд пользователя; в конце `cleanup`.

## 7. Порядок работ

1. Модель + миграция + backfill (проверить на копии).
2. `domain/publications.py`: `remember`, `group_publications`, SQL-выражения.
3. `upsert_vacancy` + тесты диапазона.
4. Сортировка и фильтры ленты + API-схемы + тесты.
5. `ItemContext`/`_items`: публикации в ответе + тесты API.
6. Frontend: типы, URL, бейджи.
7. Frontend: карточка ленты, срок, доска.
8. Frontend: страница вакансии.
9. Frontend: фильтры и сортировка.
10. Прогоны: ruff, mypy, pytest, tsc, oxlint; стенд и живая проверка.
11. README, статус спеки, коммиты и PR (`Closes #183`).

## 8. Риски и решения

- **Производительность.** Два коррелированных `min/max` на строку ленты; при нескольких тысячах
  вакансий приемлемо. Если станет заметно — добавить частичный/составной индекс
  `(group_id, first_published_at)` / `(group_id, last_published_at)` и замерить `EXPLAIN`.
- **Семантика `missing`.** Фильтры дат работают по датам площадки (без fallback), а отображение и
  сортировка — с fallback `first_seen_at`, как раньше. Это осознанно: «не задано» остаётся
  осмысленным для hirify и других источников без даты.
- **Старые URL.** Если в URL есть `published_*`, невидимый период по последней публикации не
  применяется; ссылка ведёт себя как до спеки. Это важно для `expired_on` и сохранённых наборов.
- **Дедлайн.** Бэкенд `expired_positions` уже берёт максимум по группе; фронтенд переводится на
  `last_publication.at`. Отдельной миграции/пересчёта не нужно.
- **Переопубликование в том же источнике.** `published_at` в вакансии перезаписывается, но
  `first_published_at`/`last_published_at` расширяются, история ревизий миграцией учитывается.

# 048 — Задачи

- **Спека:** [spec.md](spec.md) · **План:** [plan.md](plan.md)
- Отмечать выполненные пункты `[x]`; незапланированное — в issue, не в задачи.

## 1. Данные

- [x] 1.1 Добавить в `Vacancy` (`db/models.py`) колонки `first_published_at`, `last_published_at`
      (`DateTime(timezone=True)`, nullable).
- [x] 1.2 Сгенерировать миграцию (`va db revision`), вычитать файл; `add_column` + backfill
      `UPDATE` из `published_at` и `vacancy_revisions.changes->'published_at'` (min/max).
- [x] 1.3 Проверить миграцию на копии dev-БД стендом: число дат не уменьшилось, у вакансий с
      ревизиями первая/последняя взяты из истории; `first <= last`.
- [x] 1.4 Новый `domain/publications.py`: `remember(vacancy, published_at)` — расширение
      диапазона, `NULL` не сбрасывает.
- [x] 1.5 В `upsert_vacancy` заполнять обе колонки у новой вакансии и вызывать `remember` у
      существующей; не добавлять их в `_CONTENT_FIELDS`.
- [x] 1.6 Тест `remember`: новая дата, более ранняя, более поздняя, `NULL`, повторный сбор.
- [x] 1.7 Тест upsert: создание, повторный сбор с той же/новой/пустой датой — диапазон не сужается.

## 2. Запросы дат позиции

- [x] 2.1 `GroupPublication` и `group_publications(session, group_ids)` — минимум/максимум по
      датам площадки, источник каждой даты, при равенстве меньший `id`; `first_seen_at` — только
      если дат нет ни у одной вакансии группы.
- [x] 2.2 SQL-выражения `first_published()` / `last_published()` для отображения и сортировки:
      минимум/максимум дат, fallback `first_seen_at` только если дат нет.
- [x] 2.3 SQL-выражения без fallback и `first_missing()` / `last_missing()` для фильтров.
- [x] 2.4 Тест `group_publications`: разные даты источников, равенство дат, одиночная вакансия,
      группа с датами и вакансией без даты (её `first_seen_at` не побеждает), группа без дат
      (fallback).

## 3. Лента и API

- [x] 3.1 `Sort` += `last_published`; `_sort_column` для `published` и `last_published` через
      новые выражения; `match_select` разрешает равенство первой публикацией.
- [x] 3.2 `FeedQuery`/`FeedFilters`: `last_published_from/to`; `MissingField` +=
      `last_published_at`.
- [x] 3.3 `_field_conditions`: `published_*` → первая без fallback, `last_published_*` → последняя
      без fallback; `missing` для обоих; «не задано» заменяет значение.
- [x] 3.4 `FeedPageQuery.sort` += `last_published`.
- [x] 3.5 `PublicationRef` и поля `first_publication` / `last_publication` в `VacancyItem`.
- [x] 3.6 `ItemContext.publications` + заполнение в `item_context`; `_items` отдаёт публикации и
      имена источников.
- [x] 3.7 Тесты API: поля публикаций в ленте и карточке.
- [x] 3.8 Тесты API: `sort=published` (первая), `sort=last_published` (последняя), старый
      `sort=published`; курсор не теряет и не повторяет карточки.
- [x] 3.9 Тесты API: `published_from` / `last_published_from`, `missing=published_at` /
      `last_published_at`; старые параметры работают.
- [x] 3.10 `domain/stats.py::expired_positions`: последняя публикация группы с fallback
      `first_seen_at` только при отсутствии дат; тест статистики/истёкших.
- [x] 3.11 Прогнать существующие тесты ленты; обновить ожидания порядка, если изменился.

## 4. Frontend: типы, URL, бейджи

- [x] 4.1 `api/types/vacancies.ts`: `PublicationRef`, поля в `VacancyItem`,
      `last_published_*` в `FeedFilters`, `sort: 'last_published'`.
- [x] 4.2 `lib/filters.ts`: разбор старых/новых параметров и правило «старый URL не получает
      период по последней»; сериализация `all` для обоих полей; `feedQuery` переводит оба
      относительных периода в даты.
- [x] 4.3 `lib/filterBadges.ts`: два бейджа, свои крестики; период по умолчанию — у последней.
- [x] 4.4 Проверить счётчик «Фильтры (N)» и бейджи в шапке (общий `filterBadges`).

## 5. Frontend: даты, лента, карточка

- [x] 5.1 `lib/publication.ts`: `relativeDay`, `publicationRange`, `publicationHint`,
      `formatMoment` (`DD.MM.YYYY, HH:mm`), `deadlineHint`.
- [x] 5.2 `lib/deadline.ts`: `deadlineOf` считается от `last_publication.at` (fallback для
      совместимости); бэкенд `expired_on` — по той же дате (см. 3.10).
- [x] 5.3 `VacancyCard`: диапазон дат вместо одной даты + многострочная подсказка.
- [x] 5.4 `DeadlineBadge` и `BoardPage`: срок/дата от последней публикации.
- [x] 5.5 `VacancyPage`: компактная строка «источник · диапазон · срок», источник — ссылка на
      оригинал, иконки календаря/часов, подсказки по формату спеки.
- [x] 5.6 Убрать отдельную ссылку «Открыть оригинал» и лишние импорты; «изменена
      работодателем» оставить.
- [x] 5.7 `DeadlineText` — компактный короткий текст и подсказка «Откликнуться до: …».

## 6. Frontend: фильтры и сортировка

- [x] 6.1 `FiltersPanel`: сортировка «По дате первой публикации» / «По дате последней
      публикации».
- [x] 6.2 `FiltersPanel`: два поля дат с относительным/точным режимом и «не задано»; подписи
      «Первая публикация» / «Последняя публикация»; период по умолчанию — у последней.
- [x] 6.3 Проверить переключение режима, очистку, сохранённые наборы и старые ссылки в браузере.

## 7. Проверки и документация

- [x] 7.1 `uv run ruff check .`, `uv run ruff format .`, `uv run mypy`, `uv run pytest`.
- [x] 7.2 `cd frontend && npx tsc -b && npx oxlint`.
- [x] 7.3 Стенд на копии dev-БД: миграция, лента, сортировки, фильтры, страница 3981,
      подсказки, ссылка источника; `cleanup` после.
- [x] 7.4 README: возможности/фильтры/сортировки/спеки; `specs/README.md` — 048 Implemented.
- [x] 7.5 Закоммитить спеку отдельно от кода; реализацию — небольшими коммитами; PR
      `Closes #183`, ссылка на PR в issue.

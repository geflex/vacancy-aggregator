# 002 — План

- **Статус:** Approved (2026-10-27) · **Спека:** [spec.md](spec.md)

## 1. БД (миграция `0004`)

- `vacancies`: `priority smallint null check (priority between 1 and 5)`, `notes text not null default ''`;
  индекс `(priority desc nulls last, published_at desc, id desc)` для сортировки.
- `applications`: `id`, `vacancy_id fk unique on delete cascade`, `applied_at`, `stage text`,
  `outcome text null`, `cover_letter text`, `resume_name`, `resume_type`, `resume_size`, `resume_path`.
- `application_events`: `id`, `application_id fk on delete cascade`, `created_at`, `kind`,
  `from_value`, `to_value`, `comment`.
- Значения `stage`/`outcome` — enum-ы в `domain/applications.py` (check-constraint в БД).

## 2. Домен (`domain/applications.py`)

- `apply()`, `set_stage()`, `set_outcome()`, `cancel()` — правила спеки §3, ошибки:
  `NoApplication` → 409, `MissingComment` → 422, `CannotCancel` → 409.
- `PRIORITY_LEVELS = {5: "высокий", 3: "средний", 1: "низкий"}` — единственный справочник;
  отдаётся в `GET /api/meta/fields` (вместе с полями метаданных), фронт строит переключатель из него.
- Файлы: `VA_DATA_DIR/uploads/<uuid><ext>`; запись до коммита, удаление — после коммита
  (cancel / удаление вакансии; `domain/deletion.py` собирает пути перед удалением).
  Проверка расширения и размера (10 МБ, потоково). Зависимость `python-multipart`.

## 3. API

- Роутер `api/routes/applications.py` (спека §5). `VacancyPatch` + `priority` (1..5 | null), `notes`.
- Лента (`domain/feed.py`): `left join applications`, поля `priority`, `notes`, `stage`, `outcome`,
  `other_application` (отклик у другой вакансии группы — подзапрос по `group_id`); фильтры
  `priority[]`, `has_application`, `stage[]`, `outcome[]` (`none` = без итога); `sort=priority` —
  курсор по `(coalesce(priority, 0), published_at, id)`.
- `GET /api/applications` — доска: отклики + вакансия (заголовок, компания, источник, приоритет),
  дата последнего события; фильтры источник/приоритет/`q` (ilike по заголовку/компании).

## 4. Фронт

- Карточка вакансии: `PrioritySelect` (SegmentedControl), `ApplicationBlock` (диалоги отклика,
  этапа, итога, отмены), `Timeline` (Mantine `Timeline`), `NotesEditor` (Textarea + сохранение).
- Лента: бейджи на `VacancyCard`; заметки — Mantine `Popover` (`closeOnClickOutside`, `closeOnEscape`,
  закрытие на `scroll` окна и на смену маршрута); фильтры и сортировка в `FiltersPanel` / URL.
- Доска `/applications`: `@dnd-kit/core`, колонки этапов + «Итог», диалог при сбросе карточки;
  оптимистичное перемещение откатывается при отмене/ошибке.

## 5. Тесты

- Домен и API (маркер `db`): правила §3 (409/422), отмена, таймлайн, каскад удаления с файлом,
  сортировка/фильтры ленты, повторный сбор не трогает priority/notes/application.

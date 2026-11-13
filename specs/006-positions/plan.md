# 006 — План

Спека: [spec.md](spec.md).

## 1. Данные (миграция 0009)

- Таблица `vacancy_groups` остаётся (позиция = группа), колонки:
  `priority smallint` (1..5), `notes text ''`, `hidden bool false`,
  `resolutions jsonb '{}'` — `{field: {"from": id} | {"value": …}}`,
  `metadata jsonb '{}'`, `confirmed_metadata jsonb '{}'`, `conflicts jsonb '[]'` (ключи полей),
  `merged_stale bool false` — метаданные надо пересчитать (после миграции).
  Индексы: GIN `metadata jsonb_path_ops`, `coalesce(priority, 0) DESC`.
- `vacancies.group_id NOT NULL`; `vacancies.priority/notes/hidden` удаляются (данные переезжают в
  позицию: у группы — с canonical, они и так одинаковые; у одиночной — свои).
- Одиночным вакансиям миграция создаёт позицию одним `INSERT … SELECT … RETURNING` и проставляет
  `metadata` = эффективные значения, `confirmed_metadata` = подтверждённые (выражение из
  `feed.CONFIRMED_MD`); группам из ≥2 — `merged_stale = true`, их пересчитывает воркер
  (`positions.refresh_stale`) и `va positions refresh`.
- Новая вакансия получает позицию в `before_flush` (`db/models.py`): `VacancyGroup` с
  canonical = она сама (`relationship(..., post_update=True)`), метаданные позиции — её
  собственные. Так позицию получают и вакансии, созданные напрямую (тесты).
  **С 027 §2:** хуков нет — `position_sync.new_vacancy` (`domain/position_sync.py`).

## 2. Слияние (`domain/merge.py`, чистые функции)

- `Member(id, source_metadata, manual_metadata, metadata_origin, pending)`;
  `merge(members, canonical_id, resolutions) -> Merged(metadata, confirmed, fields)`;
  `fields: {key: FieldMerge(status, value, values: {id: (value, tier)}, resolution)}`.
- Ключи: все ключи эффективных метаданных участников, кроме `title`/`description_text`;
  пять зарплатных ключей сворачиваются в `salary`.
- `confirmed` — тот же merge по значениям участников без извлечённых (разрешения — как есть).

## 3. Позиции (`domain/groups.py`)

- `refresh(session, group_id)` — загрузить вакансии, снять разрешения «from» ушедших вакансий,
  записать `metadata/confirmed_metadata/conflicts`, `merged_stale = false`.
- Пересчёт автоматический: `before_flush` (`db/models.py`) запоминает позиции, у вакансий которых
  изменились метаданные, происхождение, `link_pending` или позиция (и позиции с изменёнными
  разрешениями/canonical), `after_flush_postexec` пересчитывает их (`refresh_sync`). Явный
  `refresh` — только после массовых `UPDATE` (слияние позиций при линковке).
  **С 027 §2:** пересчёт явный — писатели зовут `position_sync.touch` / `touch_groups` и
  `apply`; `refresh_sync` переехал в `domain/position_sync.py`.
- `link` — слить позицию `other` в позицию `current` (shared по 002, разрешения — объединение,
  расходящиеся удаляются), удалить пустую. `unlink(..., keep_values)` — новая позиция с копией
  данных (или `pre_link`). `_repair`: 0 вакансий — удалить, 1 — сбросить разрешения и снимок.
- `share` — правка `priority/notes/hidden` у позиции.

## 4. Запросы

- `feed.base_select` всегда join `VacancyGroup`; `MD = VacancyGroup.metadata`,
  `CONFIRMED_MD = VacancyGroup.confirmed_metadata`; `priority/hidden` — с позиции;
  «слинкована» — есть другая вакансия позиции; представитель — canonical.
- Доска откликов, счётчики источников, `meta` (скрытые) — join позиции.
- `autolink`: «не в группе» → «позиция из одной вакансии».

## 5. API и фронт

- `api/routes/positions.py`: compare, resolutions, pending/next. `VacancyItem` — значения
  позиции, `group_conflicts`; в `VacancyDetail` `metadata` — значения вакансии,
  `position_metadata` — позиции.
- Фронт: `pages/ComparePage.tsx` (колонки, дифф описаний — `diff` (jsdiff) по словам/строкам,
  правка на месте), ссылки «Сравнить» из «Похожих» и группы, «Следующая» для очереди;
  в `MetadataTable` — «у позиции: …» и предложение «Применить к позиции»; галочка
  «Сохранить значения позиции» при отлинковке; `group_size > 1` вместо `group_id != null`.

## 6. Риски

- Миграция живой базы: проверить на копии дев-базы (`pg_dump` → временная база → upgrade/
  downgrade), сравнить приоритеты/заметки/«скрыта» и число групп до и после.
- Забытый вызов `refresh` → устаревшие значения позиции: тест на каждый путь изменения.

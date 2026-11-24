# 043 — Задачи

## Backend

- [x] T1. Поле `remote_country` в `fields.py` (spec §2)
- [x] T2. `domain/remote_country.py`: парсеры hirehi, hirify, rvc, talanto, getmatch (spec §3.1)
- [x] T3. `domain/remote_country.py`: канонизация по реестру и `apply_remote_country` (spec §3.2)
- [x] T4. Вызов в `upsert_vacancy` и `reextract_one`; константа в `extraction_version` (spec §3.3)
- [x] T5. Фильтр: `FeedQuery`, `FeedFilters`, режимы, условие (spec §4)
- [x] T6. Фасет `remote_country` (spec §4)
- [x] T7. Подсказки `/metadata/fields` — страны и регионы реестра (spec §3.5)
- [x] T8. Тесты парсеров и канонизации (spec §3.1–3.2)
- [x] T9. Тесты upsert/reextract, фильтра и фасета (spec §4, §6)

## Frontend

- [x] T10. `FeedFilters.remote_country`, `LIST_KEYS`, `FIELD_KEYS` (spec §4)
- [x] T11. Бейдж «Страна удалёнки» (spec §4)
- [x] T12. Мультиселект в панели фильтров после «Формат» (spec §4)

## Документация и проверки

- [x] T13. README, реестр спек; спека → Implemented (spec §6)
- [x] T14. Гейты: `ruff check`, `ruff format`, `mypy`, `lint-imports`, `pytest`,
  `tsc -b` + `oxlint`; живая проверка на стенде (7178, Global/CIS, «не задано» vs «Весь мир»)

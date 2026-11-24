# 042 — Задачи

## Backend

- [x] T1. Настройки: `skills_threshold`, `skills_exclude_other_grade`, `skills_exclude_other_role`
  в `DedupSettings` и `config/settings.yaml` (spec §5)
- [x] T2. `domain/duplicates.py`: наборы навыков, коэффициент Дайса, отсечения грейда/роли (spec §4.2)
- [x] T3. `domain/duplicates.py`: текстовые и навыковые кандидаты, отклонённые пары, счётчики,
  `text_stale` (spec §3.4, §4.1)
- [x] T4. Схемы `SkillSimilarItem`, `DuplicatesCounts`, `VacancyDuplicates` (spec §6)
- [x] T5. `GET /api/vacancies/{id}/duplicates`: параметры, 404, сборка ответа (spec §6)
- [x] T6. Тесты: юнит (Дайс, фильтры) и API (счётчики, компания, порог 0, отклонения, 404)

## Frontend

- [x] T7. Типы, `useDuplicates`, ключ запроса, инвалидация (spec §6)
- [x] T8. Липкая шапка правой панели: счётчики и вкладки в URL через replace (spec §3.1–3.2)
- [x] T9. Вкладка «Вакансия»: прежние блоки без групп и похожих (spec §3.3)
- [x] T10. Вкладка «Дубли»: слинкованные, текстовые, навыки, «Слинковать по id»; строки
  кандидатов с пометками и общими навыками (spec §3.4, §4.2)
- [x] T11. Настройки в UI: порог по навыкам и две галочки (spec §5)

## Документация и проверки

- [x] T12. `README.md`, `specs/README.md`, бэклог B65; `spec.md` → Implemented (spec §7)
- [x] T13. Гейты: `ruff check`, `ruff format`, `mypy`, `lint-imports`, `pytest`,
  `tsc -b` + `oxlint`; живая проверка на стенде (вкладки, счётчики, навыки, настройки)

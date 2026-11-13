# 025 — Задачи

- [x] T1. Зависимости (`langgraph`, `langchain-*`, `sqlglot`); `AnalystPreset`, `analyst_presets`, `default_analyst_preset` в `llm.yaml` + тесты; `AnalystSettings`; `VA_ANALYST_DB_PASSWORD`.
- [x] T2. Миграция `0026_analyst`: схема и представления, роль, `analyst_runs`; модель `AnalystRun`; пароль роли в `va db upgrade`.
- [x] T3. `analyst/validate.py` + тесты.
- [x] T4. `analyst/sandbox.py`, `analyst/schema.py` + `schema.md`, `analyst/match.py` + тесты с БД.
- [x] T5. `analyst/models.py`, `analyst/graph.py`, промпты + тесты графа на фейковой модели.
- [x] T6. `analyst/runs.py`, `analyst/service.py`, API `/api/analyst/*`, `PUT /llm` с пресетами аналитика, `va ask` + тесты.
- [x] T7. Фронтенд: страница «Аналитик», пункт навигации, пресеты аналитика в настройках, типы.
- [ ] T8. Evals: `tests/evals/`, маркер `eval` — сделано; эталонные запросы всех кейсов проверены на копии dev-БД
  под ролью `va_analyst` (2026-11-10). Осталось: прогон на реальной модели и базовая линия в `plan.md` —
  нужен ключ API (в `.env` ключей нет, `data/secrets.yaml` недоступен вне контейнера).
- [x] T9. Живая проверка на стенде (2026-11-10): миграции на копии, вход роли по паролю, права роли, раздел
  «Аналитик» и пресеты в настройках без ошибок в консоли; вопросы на реальной модели (Kimi) проверил
  пользователь. Найдено и исправлено: пароль роли в `va db upgrade`; модели с рассуждениями отклоняют
  принудительный вызов инструмента — для них `tool_choice=auto`.

## Правка 2026-11-14: колонки, места, поиск по справочникам

- [x] T10. Миграция `0028_analyst_lookup`: новые колонки `analyst.vacancies`, `analyst.places`, `analyst_runs.lookups`; `places.py`, валидатор (`virtual_views`).
- [x] T11. `lookup.py` (справочники, сопоставление по синонимам), `run_many` без лимита строк; `schema.py` — источники и имена полей вместо примеров; `schema.md`.
- [x] T12. `tools.py`, `ToolWriter`, граф: диалог по протоколу инструментов, узел `lookup`, `max_lookups`/`lookup_rows`; промпт `generate_sql`.
- [x] T13. Сервис, API (`lookups` в запуске, событие `lookup`), `va ask`; фронтенд — поиски в ходе работы.
- [x] T14. Тесты графа, моделей, поиска, БД и API; eval-кейсы на места, канал и синоним.
- [ ] T15. Живая проверка на стенде и прогон eval на реальной модели (нужен ключ).
- [x] T16. Источники — справочник `sources` в `lookup` вместо списка в описании схемы (правка спеки 2026-11-14).

# 025 — Задачи

- [ ] T1. Зависимости (`langgraph`, `langchain-*`, `sqlglot`); `AnalystPreset`, `analyst_presets`, `default_analyst_preset` в `llm.yaml` + тесты; `AnalystSettings`; `VA_ANALYST_DB_PASSWORD`.
- [ ] T2. Миграция `0026_analyst`: схема и представления, роль, `analyst_runs`; модель `AnalystRun`; пароль роли в `va db upgrade`.
- [ ] T3. `analyst/validate.py` + тесты.
- [ ] T4. `analyst/sandbox.py`, `analyst/schema.py` + `schema.md`, `analyst/match.py` + тесты с БД.
- [ ] T5. `analyst/models.py`, `analyst/graph.py`, промпты + тесты графа на фейковой модели.
- [ ] T6. `analyst/runs.py`, `analyst/service.py`, API `/api/analyst/*`, `PUT /llm` с пресетами аналитика, `va ask` + тесты.
- [ ] T7. Фронтенд: страница «Аналитик», пункт навигации, пресеты аналитика в настройках, типы.
- [ ] T8. Evals: `tests/evals/`, маркер `eval`; прогон на стенде, базовая линия в `plan.md`.
- [ ] T9. Живая проверка на стенде: UI, роль, остановка, история.

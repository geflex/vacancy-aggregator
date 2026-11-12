# 026 — Задачи

- [x] T1. Зависимости (`langgraph-checkpoint-postgres`, `psycopg`); `InterviewPreset`, `interview_presets`, `default_interview_preset` + тесты; `InterviewSettings`.
- [x] T2. Миграция `0027_interview`: таблицы и схема `langgraph`; модели; `setup()` checkpointer'а в `va db upgrade`.
- [x] T3. `interview/topics.py`, `interview/profile.py` + тесты.
- [ ] T4. `interview/graph.py`, промпты + тесты графа на фейковых моделях.
- [ ] T5. `interview/store.py`, `interview/checkpoint.py`, `interview/service.py`, API `/api/interview/*`, `PUT /llm` с пресетами подготовки + тесты с БД.
- [ ] T6. Фронтенд: раздел «Подготовка», страница сессии, запуск со страницы вакансии, пресеты в настройках, типы.
- [ ] T7. Eval оценщика: кейсы и прогон (маркер `eval`); базовая линия в `plan.md` — нужен ключ.
- [ ] T8. Живая проверка на стенде; README.

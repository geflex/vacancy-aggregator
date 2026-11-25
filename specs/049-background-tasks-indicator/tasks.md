# 049 — Задачи

## Backend

- [x] `domain/tasks.py`: сборка активных прогонов и задач, лимит и сортировка.
- [x] Прогоны: `queued`/`running`, refresh и by-link, названия источников/вакансий, href.
- [x] Очередь уведомлений: неотправленные батчи отдельной задачей.
- [x] Пересчёт похожих: `stale > 0`, прогресс `total - stale` из `total`.
- [x] LLM: письмо, аналитик, чат, адаптация резюме — только `running`.
- [x] `api/schemas/tasks.py` и экспорт схем.
- [x] `api/routes/tasks.py` + регистрация в `api/app.py`.

## Frontend

- [x] Типы `ActiveTasks` и соседние в `api/types`.
- [x] Ключ и хук `useActiveTasks` с интервалом 3 с / 15 с.
- [x] `TaskDot` в `Layout.tsx`: кружок на иконке, подсказка со списком и прогрессом.
- [x] «Источники и прогоны» и «Настройки» подключены к своим группам.

## Тесты и проверки

- [x] `tests/test_tasks_db.py`: все источники задач и отсутствие завершённых.
- [x] API-тест `/api/tasks/active`: пустой и заполненный ответ.
- [x] `ruff check`, `ruff format`, `mypy`, `lint-imports`, `pytest`.
- [x] `npx tsc -b && npx oxlint`.

## Документация

- [x] Реестр `specs/README.md`.
- [x] README, если появились пользовательские возможности/команды.

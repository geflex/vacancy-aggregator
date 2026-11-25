# 049 — План

## 1. Backend

1. **`domain/tasks.py`** — сборка `ActiveTasks` из существующих таблиц:
   - `runs` + `sources` (+ `vacancies` для refresh) со статусом `queued`/`running`;
   - `run_notifications.pending_batches` — очередь уведомлений;
   - `vacancy_views.dedup_counts` — прогресс пересчёта похожих;
   - `vacancies.skills_version` — прогресс пересчёта метаданных после правки реестров;
   - `llm_generations`, `analyst_runs`, `chat_messages` (+ `chat_threads`), `cv_adaptations`
     со статусом `running`.
   Возвращаются датаклассы `ActiveTask`, `TaskProgress`, `ActiveTasks`; сортировка и лимит 20.
2. **`api/schemas/tasks.py`** — Pydantic-модели ответа, экспорт в `api/schemas/__init__.py`.
3. **`api/routes/tasks.py`** — `GET /api/tasks/active`, только вызов домена; зарегистрировать
   в `api/app.py`.
4. Миграций нет: все данные уже есть в БД.

Слой: роут не импортирует SQLAlchemy (027 §3.1), запросы — в домене.

## 2. Frontend

1. `api/types/tasks.ts` — типы `ActiveTasks`, `ActiveTaskGroup`, `ActiveTask`, `TaskProgress`.
2. `api/hooks/tasks.ts` + `keys.activeTasks` — опрос 3 с при наличии задач, 15 с без.
3. `components/Layout.tsx`:
   - `TaskDot` — `Indicator` на иконке пункта + `Tooltip` со списком, прогрессом и статусами;
   - «Источники и прогоны» — прогоны, «Настройки» — задачи;
   - кружок скрыт при пустом списке, пульсирует только при `running`.
4. Типы API синхронизировать вручную с backend-схемами.

## 3. Тесты

- `tests/test_tasks_db.py`: прогоны (включая refresh и by-link), очередь уведомлений, прогресс
  дедупликации, `running`-строки LLM; завершённые/старые строки не попадают.
- `tests/test_tasks_api.py` (или в существующем `test_api.py`): ответ `/api/tasks/active`,
  пустой ответ при отсутствии работы, разделение прогонов и задач.
- Прогресс дедупликации проверять на временных данных, не на `config/settings.yaml`.

## 4. Проверки

`uv run ruff check .`, `uv run ruff format .`, `uv run mypy`, `uv run lint-imports`,
`uv run pytest`, во фронтенде — `npx tsc -b && npx oxlint`.

## 5. Риски

- Подсчёт `stale` в `dedup_counts` — запрос по всем вакансиям; при частом опросе это лишняя
  нагрузка. Интервал 15 с без задач и 3 с с задачами достаточен для одного пользователя.
- Очередь уведомлений может вспыхивать на секунду после завершения прогона — это правда,
  сообщение действительно ждёт отправки; подсказка не утверждает, что отправка идёт.
- Если воркер не запущен, пересчёт похожих остаётся «в очереди» — так и есть; это не ложное
  «выполняется».

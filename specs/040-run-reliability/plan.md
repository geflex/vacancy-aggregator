# 040 — План реализации

## 1. Backend

### 1.1 Прогресс прогона (`domain/run_lists.py`, `runs/pipeline.py`, `runs/recheck.py`)

- `domain.run_lists`:
  - `save_events(session, run_id, events)` — `INSERT … ON CONFLICT ON CONSTRAINT
    uq_run_vacancies_run_vacancy DO UPDATE`: снимок из `EXCLUDED`, флаги `OR`,
    `position` не меняется. Позиция новой строки — `max(position) + 1` в прогоне.
    Компании — `registry.refs_of` как сейчас.
  - `save_progress(session, run_id, result, events)` — `UPDATE runs` счётчиками
    (`fetched`, `matched`, `created`, `updated`, `skipped`, `hidden_language`,
    `deleted_language`) + `save_events` в той же транзакции.
  - `save_run_lists` удаляется (её роль выполняет `save_progress`).
- `runs/pipeline._process_batch`: копит события батча локально и в конце зовёт
  `save_progress` (оба списка `NewVacancy` остаются в `RunResult` для тестов и вызывающих).
  Финальная транзакция статуса больше не пишет списки.
- `runs/recheck.py`: `save_progress` внутри существующих транзакций `apply_item`/`apply_miss`/
  `apply_gone` (события — по одной вакансии).

### 1.2 Локи прогонов (`runs/locks.py`)

- `source_key(source_id)` → `hashtext("run:<source_id>")` (как сейчас).
- `vacancy_key(run_id)` → `hashtext("run-vacancy:<run_id>")`.
- `hold(sessionmaker, key)` — сеансовый advisory-lock на AUTOCOMMIT-соединении;
  `LockBusy`, если занят.
- `run_source` переводится на `hold`; поведение занятого лока не меняется
  (`RunInProgress`, удаление квитированного прогона).
- `refresh_vacancy` оборачивается в `hold(vacancy_key(run_id))`; `add_by_link` наследует
  (вызывается изнутри). `LockBusy` → ошибка в лог, прогон остаётся `queued`.

### 1.3 Прерывание, добор, уборка (`runs/maintenance.py`)

- `mark_interrupted(session, *, error) -> list[int]`: `running` + свободный lock
  (`source_key` / `vacancy_key`) → `failed`, `finished_at`, `interrupted_at`, текст
  «прервано: …» (`RETURNING id`). Заменяет `fail_interrupted_runs`.
- `enqueue_recoveries(session, settings) -> uuid.UUID | None`: последний по `id`
  прогон источника на каждый источник, у которого `interrupted_at` заполнен, нет
  дочернего `recovery_of_id`, источник включён, сбор включён, нет активного прогона;
  создаёт один батч `trigger="recovery"` + `recovery_of_id`, `NOTIFY runs`.
- `NOTIFY` канала — общий `CHANNEL` из `runs/queue.py`.

### 1.4 Уведомления (`domain/run_notifications.py`, `notify/telegram_bot.py`)

- `domain/run_notifications`:
  - `batch_runs(session, batch_id)` — завершённые (`not queued/running`) `notify`-прогоны
    батча с `notified_at IS NULL`;
  - `pending_batches(session, limit)` — те же, сгруппированные по `batch_id`, только
    если в батче нет активных прогонов, `finished_at` за последние 24 часа;
  - `mark_handled(session, ids)`; `mark_stale(session)` — старше 24 часов считаются
    обработанными без отправки.
- `domain/notification_context.build_batch_context(session, settings, runs, extra=())`:
  `RunInfo` из строк `runs`, списки из `run_vacancies`, `extra` — синтетические «busy».
  `build_run_context` — тонкая обёртка: находит прогоны по `run_id` результатов,
  остальные отдаёт в `extra` (тесты и вызовы сохраняются).
- `notify/telegram_bot.notify_batch(batch_id, settings, env, *, busy=())`:
  рендер из базы, `should_notify` по строкам, пустой рендер/выключенные уведомления/
  нет токена → `mark_handled`; ошибка Telegram → не помечать; успех → `mark_handled`.
- `send_pending(settings, env, sessionmaker)`: `mark_stale`, затем по батчам
  `pending_batches` — тот же код отправки; возвращает число отправленных.
- `notify_results` удаляется, `scheduler/batch.py` передаёт `batch_id` и `busy` (прогоны,
  не получившие lock).

### 1.5 Воркер (`scheduler/worker.py`, `config/models.py`, `docker-compose.yml`)

- `WorkerSettings.shutdown_grace_s: int = Field(120, ge=0, le=3600)`.
- `Worker`: `_stopping`, `_stop` (asyncio.Event), обработчики SIGTERM/SIGINT через
  `loop.add_signal_handler`; `process_queue`/`_flush_scheduled` не стартуют при остановке.
- Старт: `_maintain()` (mark → recoveries → send pending) до запуска петель;
  `_maintenance_loop` — тот же проход каждые `SWEEP_INTERVAL_S = 300` с.
- Остановка: scheduler shutdown, ожидание `_tasks` до грейса, отмена остатка,
  `mark_interrupted(error="прервано: остановка воркера")`, `runtime.shutdown`.
- `docker-compose.yml`: `stop_grace_period: 2m10s` у `worker`.

### 1.6 БД и миграция

- `db/models.py`, `Run`: `notified_at`, `interrupted_at`, `recovery_of_id`
  (FK `runs.id` ON DELETE SET NULL); частичные индексы:
  `ix_runs_pending_notify` по `finished_at` (`notified_at IS NULL AND notify AND
  finished_at IS NOT NULL`), `ix_runs_recovery` по `interrupted_at`
  (`interrupted_at IS NOT NULL AND recovery_of_id IS NULL`).
- Миграция `0041_run_delivery_and_recovery.py`: колонки, индексы, бэкфилл
  `notified_at = finished_at` для завершённых.
- `queued_batches` возвращает батч с триггером, чтобы добор шёл как `recovery`
  (а не `manual`).

### 1.7 API и фронт

- `RunOut`: `interrupted_at`, `recovery_of_id`.
- `frontend/src/api/types/sources.ts`: те же поля; `TRIGGERS.recovery` —
  «добор после прерывания».

### 1.8 Зависший живой прогон (issue #109)

- `db/models.py`, `Run`: `progress_at`; миграция `0042_run_progress.py` (бэкфилл
  `progress_at = started_at` у `running`).
- `domain/run_lists.save_progress`: `progress_at = now()` в том же `UPDATE`, что и счётчики.
- Старт прогонов (`runs/pipeline._run_locked`, `runs/refresh._refresh_locked`,
  `runs/by_link.add_by_link`): `progress_at = now()` вместе со `status = running`.
- `runs/stall.py`: `StallGuard` — сторож текущей задачи; раз в
  `min(60, max(timeout / 4, 0.05))` с читает `status`/`progress_at`/`started_at`
  прогона; нет прогресса дольше `timeout` → `stalled = True`, `task.cancel()`.
  Свою отмену сторож подавляет (прогон дописывает финальный статус сам), чужую
  (остановка воркера) — пропускает дальше. Отмена — только задача своего прогона.
- `config/models.py`: `WorkerSettings.stall_timeout_s: int = Field(1200, ge=0, le=86400)`
  (0 — выключить сторожа).
- Финальные транзакции прогонов при `guard.stalled`: `failed`, `finished_at`,
  `interrupted_at`, «прервано: нет прогресса N мин»; счётчики из памяти не
  перезаписываются (что сохранилось — то и осталось), курсор источника не двигается.
- `connectors/browser.py`: `tracing.stop()`/`context.close()` и
  `runtime.shutdown()` — `asyncio.wait_for` с `CLOSE_TIMEOUT_S = 10`, предупреждение
  в лог по таймауту.
- `docker-compose.yml`: `init: true` в общем якоре `x-app` (api и worker).

## 2. Тесты

- `test_run_lists_db.py`: upsert `save_progress` — одна строка, объединение флагов,
  снимок последнего события, позиция первого появления.
- `test_worker.py` / новый `test_maintenance.py`: прерывание source/one-vacancy
  по свободному/занятому локу; `interrupted_at`; добор (условия, `recovery_of_id`,
  отсутствие при выключенном сборе и при наличии добора).
- `test_notify.py` и db-тесты: батч не отправляется с активным прогоном; успешная
  отправка помечает `notified_at`; ошибка отправки не помечает; пустой рендер и
  выключенные уведомления помечают; старые прогоны помечаются без отправки;
  сообщение прерванного прогона содержит его частичные списки.
- `test_notification_context_db.py` — без изменений (обёртка `build_run_context`)
  плюс проверка, что `RunInfo` берётся из базы.
- `test_stall_db.py`: фейковый зависший прогон (`stall_timeout_s = 1`) — `failed`,
  `interrupted_at`, текст «нет прогресса», lock свободен; прогон с прогрессом
  (батчи каждые < timeout) завершается успешно; счётчики после отмены — только
  сохранённые.
- `test_browser_pace.py`/новый: зависшее закрытие (`tracing.stop`, `context.close`,
  `playwright.stop`) не дольше таймаута, предупреждение в лог.
- Проверки: `ruff check/format`, `mypy`, `lint-imports`, `pytest`, `tsc -b`, `oxlint`.

## 3. Риски

- `ON CONFLICT DO UPDATE` с несколькими строками одного `vacancy_id` в одном
  `INSERT` — поэтому события сначала схлопываются `_merged`.
- Позиция новой строки через `max(position)+1` в транзакции батча: гонок нет,
  прогон исполняется под своим advisory-lock.
- Досылка и живая отправка могут пересечься (два воркера) — принято; один воркер.
- `build_run_context` теперь читает БД: тесты, создающие контекст без коммита
  прогона, должны коммитить (сейчас коммитят).
- Сетевой вызов Telegram внутри `_maintain` — ошибки только логируются.
- Сторож подавляет отмену, которую вызвал сам; внешняя отмена (остановка воркера)
  проходит дальше. Отмена задачи прогона не должна задевать соседние прогоны батча:
  задача у каждого источника своя (`asyncio.gather`).

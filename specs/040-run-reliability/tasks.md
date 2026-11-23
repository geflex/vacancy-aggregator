# 040 — Задачи

- [x] 1. Спека `Approved`, план и задачи; реестр спек; правки 039 §4.2 и 001 §6.1
      с записями в «Истории изменений».
- [x] 2. `db/models.py` + миграция `0041`: `notified_at`, `interrupted_at`,
      `recovery_of_id`, частичные индексы, бэкфилл `notified_at`.
- [x] 3. `domain/run_lists.py`: `save_events` (upsert), `save_progress`; удалить
      `save_run_lists`; обновить `pipeline._process_batch` и `recheck`.
- [x] 4. `runs/locks.py`: ключи локов и `hold`; `run_source` на `hold`;
      `refresh_vacancy` под `vacancy_key`.
- [x] 5. `runs/maintenance.py`: `mark_interrupted`, `enqueue_recoveries`;
      `queued_batches` с триггером; `process_queue` запускает `recovery` с нужным триггером.
- [x] 6. `domain/run_notifications.py` и `build_batch_context`/`build_run_context`
      из базы; `notify_batch`, `send_pending`; `run_batch` передаёт `batch_id` и `busy`.
- [x] 7. Воркер: `shutdown_grace_s`, сигналы, мягкая остановка, проход уборки;
      `docker-compose.yml` `stop_grace_period`.
- [x] 8. API `RunOut` и типы/подписи фронта.
- [x] 9. Тесты: upsert прогресса, прерывание/добор, досылка уведомлений,
      контекст из базы.
- [x] 10. README (возможности/поведение воркера/переменные), «История» 040.
- [x] 11. Проверки ruff/mypy/lint-imports/pytest, tsc/oxlint; сквозной тест
      «смерть процесса → пометка → добор → сообщение»; PR.
- [ ] 12. Живая проверка kill -9 воркера на стенде (после мёрджа/на рабочем
      приложении; автоматизированный сквозной тест уже покрывает сценарий).

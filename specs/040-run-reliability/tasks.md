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
- [x] 12. Живая проверка на стенде (копия dev-БД): kill -9 воркера на батче
      20/15 — прогон остался `running`, счётчики и 15 строк списка сохранились;
      рестарт пометил его `failed` + `interrupted_at`, история и деталь показали
      частичные данные; добор `recovery` с `recovery_of_id` прошёл (80/66) и
      завершился успешно. Досылка с неверным токеном падала и повторялась каждые
      5 минут, при выключенных уведомлениях прогоны помечены обработанными.
      SIGTERM остановил воркер мягко. Стенд убран (`cleanup`).
- [x] 13. Issue #109: спека §5.3/§6.4, `progress_at` + миграция `0042`, сторож
      `runs/stall.py`, `worker.stall_timeout_s`, финальные статусы при отмене.
- [x] 14. Issue #109: ограниченное закрытие браузера, `init: true` в
      `docker-compose.yml`.
- [x] 15. Issue #109: тесты сторожа (зависший/с прогрессом, lock свободен,
      счётчики), тест зависшего закрытия; проверки ruff/mypy/lint-imports/pytest.
- [x] 16. Issue #109: живая проверка на стенде (копия dev-БД, миграция 0042):
      с `stall_timeout_s: 5` прогон talanto снят сторожем через 5 с — `failed`,
      `interrupted_at`, «прервано: нет прогресса…»; зависшее закрытие браузера
      оборвано через 10 с с предупреждением `context.close did not finish in 10s`;
      следующий запуск источника не заблокирован (lock свободен), с
      `stall_timeout_s: 1200` обычный прогон завершился успешно. Воркер стенда
      зомби не оставил. `init: true` проверен в `docker compose config`
      (api и worker); счёт зомби в рабочем контейнере — после пересоздания
      контейнеров из `main` (из ветки рабочие контейнеры не пересобирались). Стенд убран.

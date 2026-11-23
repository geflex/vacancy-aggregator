# 038 — Задачи

- [x] 1. Спека утверждена, статус `Approved`.
- [x] 2. `NotificationSettings`/`NotificationSet`/`NotificationEvent` в `config/models.py`.
- [x] 3. `domain/notification_sets.py`: отбор по наборам, оценки, дедупликация, «Все».
- [x] 4. `notify/telegram_bot.py`: `should_notify`, `format_message` с наборами, разбиение
      сообщения, расчёт сводки в `notify_results`.
- [x] 5. `scheduler/batch.py`: передать `sessionmaker` (не потребовалось: `get_sessionmaker`).
- [x] 6. Обновить `config/settings.yaml` на новую схему.
- [x] 7. Вкладка «Уведомления» и карточки в фронте; `lib/settings.ts`.
- [x] 8. Тесты: `test_notify.py`, `test_notification_sets_db.py`, конфиг.
- [x] 9. README и реестр спек.
- [x] 10. Проверки ruff/mypy/lint-imports/pytest и tsc/oxlint; PR.

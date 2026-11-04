# 019 — Задачи

- [x] T1. `db/backup.py`: `dump`, `prune`, `list_backups`, `StartupBackup`, `restore`;
      `EnvSettings.db_backup`.
- [x] T2. `va db upgrade` / `downgrade`: бэкап перед применёнными шагами; `va db backup`,
      `va db backups`, `va db restore`.
- [x] T3. `lifespan`: бэкап перед коммитом переносов 018 и 016; `BackupError` не даёт стартовать.
- [x] T4. `VA_DB_BACKUP=0` в тестах и на стенде.
- [x] T5. Dockerfile: `postgresql-client-17` из PGDG; README.
- [x] T6. Тесты (чистые и `db`).
- [x] T7. Живая проверка на копии dev-БД: upgrade с `0017` создаёт бэкап, restore возвращает
      ревизию; образ собирается и `pg_dump --version` = 17.

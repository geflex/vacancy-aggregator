# 019 — План: бэкап базы перед миграциями

## Модули

### `db/backup.py` (новый)
- `BackupError` — бэкап не получился (нет `pg_dump`, ненулевой код, нет места).
- `backups_dir(env)` → `env.data_dir / "backups"`.
- `dump(env, reason) -> Path`: `pg_dump -Fc` во временный `….dump.partial`, по успеху
  переименовывается в `va-<YYYYMMDD-HHMMSS>-<reason>.dump`. Подключение берётся из `DATABASE_URL`
  (`make_url`, драйвер → `postgresql`, пароль передаётся через `PGPASSWORD`). Проверять версию
  отдельно не нужно: `pg_dump` старше сервера сам завершается с ошибкой «server version mismatch».
  После автоматического бэкапа вызывается `prune`.
- `prune(dir, keep=10)` — удаляет старые **автоматические** бэкапы (причина `alembic-*` или
  `startup`). `manual` и `pre-restore` не трогаются.
- `list_backups(dir)` — файлы, время, размер, по порядку имени (то есть по времени).
- Включено ли — поле `EnvSettings.db_backup` (`VA_DB_BACKUP`, по умолчанию true).
- `StartupBackup` — один бэкап на процесс: `await ensure()` (через `asyncio.to_thread`) снимает
  бэкап при первом вызове, дальше ничего не делает. Если бэкапы выключены, тоже ничего не делает.
- `restore(env, file)`: проверка подключений к базе (`pg_stat_activity` через служебную базу
  `postgres`), затем `DROP DATABASE` / `CREATE DATABASE`, затем
  `pg_restore --no-owner --exit-on-error`.

### Перенос данных при старте (`api/app.py`)
Шаг считает свои изменения в открытой транзакции (`upgrade_documents` и `backfill` уже возвращают
число изменённых). Если оно больше нуля, до коммита вызывается `StartupBackup.ensure()`. `pg_dump`
идёт отдельным подключением и по MVCC видит базу **до** незакоммиченных изменений, так что
снимок — состояние до миграции. Блокировки совместимы: `ROW EXCLUSIVE` шага и `ACCESS SHARE`
у `pg_dump`. Если `BackupError`, транзакция откатывается и ошибка пробрасывается из `lifespan`:
API не стартует. Прочие ошибки шагов, как и раньше, логируются.

Решение «посчитать → бэкап → коммит» лучше отдельной проверки «нужен ли перенос»: проверка могла
бы расходиться с самим шагом. Например, `backfill` пропускает отклики без файла, и проверка
считала бы их ожидающими на каждом старте.

### Схема (`cli.py`)
`va db upgrade` / `downgrade`: текущие ревизии берутся из `MigrationContext` (через async engine,
`run_sync`), шаги — из `ScriptDirectory.iterate_revisions`: для upgrade `(target, current)`, для
downgrade `(current, target)`. Если шагов нет, бэкап не нужен. Если цель не разбирается (например,
относительная), бэкап делается на всякий случай. Причина: `alembic-<from>-<to>`, где `base` —
пустая база. Бэкап вызывается до `command.upgrade` / `command.downgrade`, а `BackupError` →
сообщение и `Exit(1)`.

Новые команды: `va db backup`, `va db backups`, `va db restore FILE [--yes]`.

### Окружение
- `Dockerfile`: `postgresql-client-17` из PGDG (`postgresql-common` +
  `apt.postgresql.org.sh -y`). Отдельный слой ставится после Chrome и перед `COPY src`, чтобы
  не пересобирать TeX и Chrome.
- `tests/conftest.py`: `VA_DB_BACKUP=0` по умолчанию.
- `scripts/stand.py`: `VA_DB_BACKUP=0` в окружении стенда.
- README: раздел про бэкапы и восстановление из docker.

## Тесты
- Чистые: `prune`, имя файла, разбор шагов Alembic (`iterate_revisions`), `StartupBackup`.
- `db`: `dump` → `restore` на временной базе (нужны `pg_dump`/`pg_restore` на хосте, иначе skip);
  ошибка `pg_dump` (подменённый бинарник) → `BackupError` и нет `.dump`; шаг старта со старым
  документом делает ровно один бэкап, а без изменений — ни одного; при `BackupError` документ
  не изменён.

## Риски
- `pg_dump` хоста (18) новее сервера (17) — это нормально. Старше — ошибка, и это правильно.
- Перезапуск `api` в цикле при постоянной ошибке бэкапа — сознательный выбор (спека §3).

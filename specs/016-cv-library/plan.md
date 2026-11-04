# 016 — План

Спека: [spec.md](spec.md).

## Модель и миграция `0017_cv_library`

- `cv_snapshots`: `name`, `cv_variant_id` (FK `SET NULL`), `lang`, `level`, `content_hash`,
  `pdf_name/pdf_path/pdf_size`, `source_name/source_type/source_path`, `markdown`, `text`,
  `resolved` (JSONB, nullable), `experience` (JSONB), `errors`, `warnings`, `has_extra_skills`,
  `created_at`, `updated_at`; индекс `(cv_variant_id, content_hash)`.
- `cv_files`: `name`, `filename`, `content_type`, `size`, `path`, `sha256` (index), `lang`, `level`,
  `note`, `origin` (`application|upload`), `created_at`, `updated_at`.
- `applications`: `cv_snapshot_id`, `cv_file_id` (FK `SET NULL`).
- Перенос старых откликов (§3.4, §4.2) — не в Alembic (нужны рендер и реестр навыков), а
  идемпотентной функцией `domain/cv_library.backfill` при старте API: отклики без
  `cv_snapshot_id`/`cv_file_id`. В контейнере `api` она выполняется сразу после `va db upgrade`.

## Backend

- `domain/cv_library.py`: снимки (создание из варианта с дедупликацией по хэшу, переименование,
  удаление), файлы (загрузка с дедупликацией по SHA-256, свойства, удаление), чистка «осиротевших»
  снимков/файлов и вычисление физически ненужных путей, выдача библиотеки (фильтры, сортировка,
  дерево/список, страницы — в Python по уже загруженным строкам: вариантов десятки, снимки и файлы
  не пересобираются), копия варианта, экспорт/импорт zip.
- `routes/applications.py`: `cv_snapshot_id`, `cv_file_id`; отмена и удаление вакансии — через чистку.
- `routes/cv.py`: `/library`, `/variants/{id}/copy`, `/snapshots/*`, `/files/*`, экспорт zip,
  `/import-archive`; `cv-matches` — со снимками.

## Frontend

- `CvListPage`: фильтры (URL + localStorage), переключатель дерево/список, страницы, строки трёх типов,
  «Загрузить файл», «Копировать», экспорт с галочкой, импорт JSON/zip.
- `CvSnapshotPage` (`/cv/snapshots/:id`), `CvFilePage` (`/cv/files/:id`).
- Диалог отклика: снимки в выборе, файл «новый / из библиотеки». Блок «Отклик» — ссылки на снимок/файл.
- Редактор варианта — «Копировать»; «Резюме под вакансию» — режим «копия».

## Риски

- Общие пути файлов у отклика и элемента библиотеки: удаление только при отсутствии ссылок (§10).
- `ResolvedCv` в снимке может перестать валидироваться после правки модели — хранится как JSONB и
  читается лениво (только для будущего наследования; показ использует готовые тексты/файлы).

# 020 — План

Спека: [spec.md](spec.md).

## Модель и миграция `0019_cv_documents`

- `cv_documents`: `name`, `body` (текст LaTeX), `initial_body` (исходный текст, §8), `lang`,
  `level`, `note`, `vacancy_id` (FK `SET NULL`), `source_variant_id` / `source_snapshot_id`
  (FK `SET NULL`; check — не обе), `experience` (JSONB `{ключ навыка: годы}` — тот же формат
  `Experience`, что у снимков и `cv/match.py`), `build_ok` (bool, nullable — ещё не собирался),
  `build_pages`, `build_error`, `version` (счётчик для 409 при PUT, как у профиля),
  `created_at`, `updated_at`.
- `cv_snapshots`: + `document_id` (FK `SET NULL`); check — не оба `cv_variant_id` и `document_id`;
  индекс `(document_id, content_hash)`.
- `applications`: без изменений — отклик ссылается на снимок (`cv_snapshot_id`), документ
  виден через снимок; `cv_variant_id` у отклика документом — пусто.

## Backend

- **`domain/cv_documents.py`** (новый):
  - создание: `empty` (каркас — константа), `variant` (`cv_domain.build(..., pdf=False)` →
    `source`; только движок `latex`, строго — ошибки разрешения → 422; опыт — `variant_experience`),
    `snapshot` (исходник из файла снимка, только `.tex`; опыт — `snapshot.experience`),
    `document` (копия), загрузка (`.tex`, UTF-8, ≤ 1 МБ);
  - сборка: `latex.build` через `PdfCache.get_or_build("latex", body, …)` — тот же кэш, что у
    вариантов (ключ по тексту); ошибка → строка из лога LuaLaTeX (как у шаблонов);
  - сохранение текста (проверка `version`), сборка после сохранения → `build_ok/pages/error`;
  - свойства и опыт (PATCH): навыки — по каноническому ключу реестра;
  - удаление (снимки остаются: FK `SET NULL`).
- **Снимок документа** — `cv_library.snapshot_of_document`: `content_hash = sha256(body)`,
  дедупликация по `(document_id, content_hash)`; PDF и `.tex` — в `uploads/` через `ResumeStore`;
  `plain_text` — `llm.resume.pdf_text(pdf)`; `experience`, `lang`, `level` — из документа;
  `resolved/markdown/overrides/profile_version_id` — пусто. Копия/наследник снимка (017) уже
  отказывает снимку без основы (409) — сообщение уточнить для снимка документа.
- **Мэтч:** `cv_matches` → + `documents: {id: Match}` по `document.experience`;
  `ranking_experience` принимает `variant:{id}` / `document:{id}`; параметр ленты `rank_by` —
  строка, голое число = вариант (старые закладки работают).
- **Письмо (015):** `POST /cover-letter` — + `cv_document_id`: собрать PDF (из кэша) → тот же путь,
  что у PDF-файла (`pdf_input` → файлом, иначе `pdf_text`); в записи генерации —
  `resume_mode = document`, `cv_document_id`.
- **Отклик:** `routes/applications.py` — + `cv_document_id` (ровно одно из пяти); документ, который
  не собирается, → 422.
- **Библиотека** (`cv_library._items`/`_matches`): тип `document`, ключ `document:{id}`, родитель
  в дереве — основа (вариант/снимок), снимки документа — под ним; фильтры §7 (тип, проблема
  «не собирается», «основа» — с документами потомков), поиск по названию/вакансии.
- **Переименование навыка** в реестре (009 §3.4) — переименовать ключ и в `cv_documents.experience`
  (документ «живой», в отличие от снимка).
- **Экспорт/импорт:** документы — в JSON (`documents`) и zip; ссылки на основу/вакансию —
  переводятся (основа) или обнуляются (вакансия не экспортируется, как у вариантов); снимки
  документов — с `document_id`, переведённым на новые id.
- **Routes** (`routes/cv.py`): `/documents` (POST создать, GET список для выбора), `/documents/upload`,
  `/documents/{id}` (GET/PUT/PATCH/DELETE), `/documents/preview` (POST текст → PDF или ошибка),
  `/documents/{id}/pdf`, `/source`; `cv-matches` — с документами.

## Frontend

- **`CvDocumentPage`** (`/cv/documents/:id`): поле кода и предпросмотр — вынести общий
  код-редактор/предпросмотр из `CvTemplatesPage` в `components/cv/` и переиспользовать;
  шапка (название, язык, уровень, заметка, вакансия, основа, отклики); панель «Навыки»
  (список с годами, добавить из реестра через Picker, убрать) и «Навыки вакансии» с оценкой при
  вакансии; предупреждение о несохранённых правках.
- **`CvListPage`:** тип и значок «TeX», строки документов в дереве/списке, «TeX-документ» (пустой /
  загрузить), фильтры.
- **«Править как TeX»** — `CreateDocumentModal` (название, вакансия) из строки варианта/снимка,
  редактора варианта, страницы снимка; «Резюме под вакансию» — режим «TeX-документ из…».
- **Диалог отклика** (`components/Application.tsx`): группа «TeX-документы», мэтч, выбор по
  умолчанию (документ вакансии → вариант вакансии), «Поправить TeX…» → создать документ и
  `window.open` редактора; перезагрузка списка при `focus` окна. Письмо по документу.
- **Лента:** «Ранжировать по» — документы в списке; `rank_by` — строка.
- **Снимок документа** (`CvSnapshotPage`): без Markdown, без «Копировать/Наследник», есть
  «Править как TeX», ссылка на документ.
- Типы `api/types.ts` — синхронно со `schemas.py`.

## Риски

- **Время сборки при сохранении:** LuaLaTeX — секунды; сохранение ждёт сборки. Предпросмотр того же
  текста уже положил PDF в кэш — обычно попадание. Если нет — ок, сборка ограничена таймаутом.
- **Номер строки ошибки** — в документе он и есть номер строки текста (без Jinja) — проще, чем у
  шаблонов.
- **Текст из PDF для письма** — качество извлечения pypdf у LaTeX-вёрстки (лигатуры, колонки) может
  быть хуже TXT варианта — проверить вживую на своём резюме.
- `rank_by` int → строка: проверить, что старые закладки (`rank_by=12`) работают.

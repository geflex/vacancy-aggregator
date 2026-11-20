# 034 — План: генерация письма по снимку и файлу из библиотеки

Спека: [spec.md](spec.md).

## 1. Backend

### 1.1 Вход эндпоинта
`src/vacancy_aggregator/api/routes/llm.py`, `cover_letter`:

- добавить form-поля `cv_snapshot_id: int | None`, `cv_file_id: int | None`;
- условие «ровно один вход» расширить до пяти: `resume`, `cv_variant_id`, `cv_document_id`,
  `cv_snapshot_id`, `cv_file_id` (как в `applications.apply`, 016 §11);
- добавить `ResumesDep` — нужен, чтобы прочитать байты библиотечного файла из `uploads/`.

### 1.2 Снимок
- `library.get_snapshot(session, cv_snapshot_id)`, `CvError` → 422 (как у варианта).
- `snapshot.resolved is None` → 422 «у снимка нет итогового резюме для генерации».
- Текст — по встроенному TXT-шаблону без контактов: `ResolvedCv.model_validate(resolved["cv"])`
  (так же, как `copies._text_of`), затем `prompt.resume_text(cv)`.
- Запись истории: `resume_mode = "snapshot"`, `resume_filename = snapshot.name`, `resume_sha256`
  пусто; `cv_variant_id` не заполняется (у снимка документа его нет; связь не нужна).

### 1.3 Файл из библиотеки
- `library.get_file(session, cv_file_id)` (CvError → 422).
- Читать байты: `resumes.path(item.path).read_bytes()`.
- `resume_files.kind(item.filename)` должен быть `"text"`; иначе 422 с подсказкой §3 спеки.
- Текст: `resume_files.text_of(content)` (`ResumeFileError` → 422, как у загружаемого).
- Запись истории: `resume_mode = "text"`, `resume_filename = item.filename`,
  `resume_sha256 = item.sha256`.

### 1.4 Чистые функции
- `llm/resume.py`: константа `LIBRARY_UNSUPPORTED` и `library_text(filename, content) -> str`,
  инкапсулирующая `kind`/`text_of` и ошибку для не-TXT/MD (тестируется без сети).
- `llm/prompt.py`: `snapshot_text(resolved: dict | None) -> str | None` — сборка резюме снимка
  (None, если `resolved` нет); покрывается тестом.

### 1.5 Истории и БД
Колонок не добавляем: `resume_mode` — свободный текст (миграции нет).

## 2. Frontend

- `frontend/src/lib/llm.ts`: `libraryFileProblem(filename) -> string | null` — TXT/MD годны, иначе
  подсказка §3 (по расширению имени файла).
- `frontend/src/components/llm/CoverLetterGenerator.tsx`, `ResumeChoice`:
  - режимы `'variant' | 'document' | 'snapshot' | 'file'`;
  - поля `snapshotId?: string | null`, `fileId?: string | null` (загружаемый файл — `file`);
  - `run()`: для снимка — `cv_snapshot_id`, для библиотечного файла — `cv_file_id`;
  - `problem`: снимок без `resolved` → `unsupported`; библиотечный файл — `libraryFileProblem`;
  - предупреждение о контактах — только для файла (загружаемого и библиотечного);
  - язык по умолчанию — из `variantLang`, распространённого на снимок/файл (переименовать в
    `resumeLang` семантически, значение то же).
- `frontend/src/components/Application.tsx`:
  - `resume`-choice для генератора строит `snapshotId`/`fileId`;
  - `LIBRARY_LLM` больше не блокирует всё: `unsupported` = подсказка только для снимка без
    `resolved` и для библиотечного файла не-TXT/MD; убрать константу-заглушку.
- Типы API не меняются (новые поля — form-данные).

## 3. Тесты

- `tests/test_llm_db.py`:
  - снимок варианта: `user_prompt` совпадает с генерацией по варианту (без контактов);
    `resume_mode = snapshot`;
  - снимок без `resolved` (снять снимок, обнулить `resolved` в БД) → 422;
  - библиотечный TXT/MD → 200, `resume_mode = text`, `resume_sha256` = SHA-256 файла;
  - библиотечный PDF → 422 с подсказкой;
  - два входа сразу (`cv_snapshot_id` + `resume`) → 422.
- Чистые функции: `snapshot_text`, `library_text` — юнит-тесты.
- Frontend: `npx tsc -b && npx oxlint`; живая проверка — стенд (`scripts/stand.py`).

## 4. Документация

- `README.md`: дополнить перечень поддерживаемых входов генерации (снимок, файл библиотеки
  TXT/MD).
- `specs/README.md`: статус 034 → Implemented по завершении.

## 5. Порядок и риски

1. Backend-функции и эндпоинт + тесты.
2. Frontend (генератор и диалог) + проверка сборки.
3. Живая проверка на стенде; PR.

Риски:

- **Импорт `ResolvedCv` в роут**: уже используется `cv_domain`; валидация `resolved` из JSONB может
  упасть на старом формате — обрабатываем как «нет `resolved`» (422), не 500.
- **Чтение файла из `uploads/`**: если файла нет на диске (рассинхрон БД и тома) — понятная ошибка
  422/404, не трейсбек.

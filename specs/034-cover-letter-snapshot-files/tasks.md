# 034 — Задачи

План: [plan.md](plan.md). Спека: [spec.md](spec.md).

## Backend

- [x] T1. `llm/resume.py`: `LIBRARY_UNSUPPORTED`, `library_text(filename, content)`; тесты.
- [x] T2. `llm/prompt.py`: `snapshot_text(resolved)`; тесты.
- [x] T3. `api/routes/llm.py`: `cv_snapshot_id`, `cv_file_id`, `ResumesDep`, разбор пяти входов,
  записи истории; тесты (снимок, снимок без `resolved`, библиотечный TXT/MD, библиотечный PDF,
  два входа).

## Frontend

- [x] T4. `lib/llm.ts`: `libraryFileProblem`.
- [x] T5. `CoverLetterGenerator.tsx`: режимы `snapshot`/библиотечный файл, отправка id, подсказки,
  предупреждение о контактах, язык по умолчанию.
- [x] T6. `Application.tsx`: прокинуть `snapshotId`/`fileId`, снять общую блокировку `LIBRARY_LLM`;
  в снимке — флаг `has_resolved`.

## Проверка и документация

- [x] T7. `ruff check`, `ruff format`, `mypy`, `lint-imports`, `pytest`; `npx tsc -b && npx oxlint`.
- [x] T8. Живая проверка на стенде (`scripts/stand.py`): список снимков отдаёт `has_resolved`,
  API и фронт поднимаются; генерация с реальным ключом не проверялась (ключи на стенд не
  копируются).
- [x] T9. `README.md` (входы генерации), `specs/README.md` (статус → Implemented).

# 037 — Задачи

Порядок — как в `plan.md` §8. Отмечать только после проверки.

## 0. Спека и план

- [x] `spec.md` утверждён (Approved), открытых вопросов нет.
- [x] `plan.md` и `tasks.md` написаны.
- [x] Спека/план/задачи закоммичены отдельно от кода.

## 1. Данные и миграция

- [x] `db/models.py`: `CvAdaptation` (`cv_adaptations`) по спеке §6 — поля, типы, FK
      (`variant_id` CASCADE, `vacancy_id` SET NULL), check на `status`, индекс
      `(variant_id, created_at DESC)`.
- [x] Миграция `uv run va db revision -m "cv adaptations"`; вычитать autogenerate: JSONB
      defaults, ondelete, индекс, check.
- [x] Накатить на временную базу (`DATABASE_URL=…`, `va db current` проверить цель), затем
      `va db downgrade -1`/`upgrade` — без ошибок; dev-БД не трогать.
- [x] `tailor/store.py`: `start`, `finish`, `get`, `list_`, `close`, `supersede`, `stop_stale`
      (по образцу `domain/generations.py` и `analyst/runs.py`).
- [x] `api/app.py`: `stop_stale` для адаптаций рядом с генерациями писем.

## 2. Схема, вход и проверка (без сети)

- [x] `tailor/schema.py`: `TailorReply`, `RawSuggestion` (все виды §3.1), `Suggestion`,
      `SuggestionKind`, подписи разделов/видов.
- [x] `tailor/material.py`: `resume_material` (заголовок, «О себе», компании, должности,
      стеки, проекты, достижения, формулировки, скрытые компании, группы, скрытые навыки,
      «мои навыки», без контактов).
- [x] `tailor/material.py`: `vacancy_material` (должность, компания, описание, навыки позиции
      со статусами 009 §4.4) и `user_prompt` в порядке «Резюме» → «Вакансия» → язык; вакансия —
      `data`, не инструкции.
- [x] `tailor/prompts/suggest.txt`: правила §4.3 (только id из входа, без выдумок, заголовок,
      должность, стек, формулировки, группы, порядок, причины, лимит 12).
- [x] `tailor/material.py`: `base_hash(profile, merged)` — канонический JSON, sha256.
- [x] `tailor/material.py`: `validate(reply, context)` — id/состояния/длины/конфликты/лимиты,
      порядок и пропущенные, стек, группы (новая/последняя), формулировки; `warnings`.
- [x] `tailor/material.py`: `apply_values(overrides, suggestions, context)` — тексты,
      `wording`/`text`, `position`/`position_text`, `include`, `stack`, порядки,
      `hide_in_skills`, `skill_categories`, `category_order`; взаимоисключающие поля; prune
      значений основы; id новых групп.
- [x] `tests/test_tailor_material.py`: вход, контакты не попадают, скрытые компании, группы,
      формулировки, «мои навыки», навыки вакансии; `base_hash`.
- [x] `tests/test_tailor_validate.py`: каждый вид — валидный/невалидный/пустой/конфликт;
      лимиты; порядок; новые группы и удаление; формулировки; тексты.
- [x] `tests/test_tailor_apply.py`: слияние по каждому виду, prune, группа своя/профиля,
      порядок, `clean`, `text`↔`wording`, `position`↔`position_text`.

## 3. Пресеты и настройки LLM

- [x] `llm/config.py`: `TAILOR_STEPS`, `TailorPreset`, поля `tailor_presets` /
      `default_tailor_preset`, `tailor_preset()`, проверки `parse_config`.
- [x] `api/schemas/llm.py`: поля группы в `LlmConfigOut` / `LlmConfigWrite`.
- [x] `api/routes/llm.py`: `GET /llm` — группа и `default_tailor_prompts`; `PUT /llm` не
      трогает группу, если не прислали.
- [x] `config/llm.yaml`: `tailor_presets` (дешёвые модели), `default_tailor_preset`, комментарий.
- [x] `tests/test_llm.py`: разбор группы (свои данные), дефолт, ошибки; `GET/PUT` не теряет
      группу.
- [x] `frontend/src/components/llm/AnalystPresets.tsx`: `TailorPresets` на `StepPresets`
      (шаг `suggest`); `LlmTab.tsx` — секция.
- [x] `frontend/src/api/types/llm.ts` — поля группы.

## 4. Сервис и API

- [x] `tailor/service.py`: `prepare` (пресет/провайдер/ключ, `TailorUnavailable`),
      `writer_for` (фабрика моделей + `structured`), `generate` (до 3 попыток, токены/время,
      `pending`/`error`, `superseded`), `apply` (base_hash, `Bases`, `update_variant`,
      решения, `rejected` при пустом `accepted`), `list_`/`get`.
- [x] `api/schemas/`: `CvAdaptationOut`, `CvAdaptationDetail`, `CvAdaptationApply`,
      `CvAdaptationApplied` (без `value`, промпты — только в детали).
- [x] `api/routes/cv/tailor.py`: 4 эндпоинта §7; тонкие, ошибки — `TailorError`/`CvError` →
      `HTTPException`; вариант — через `_detail`.
- [x] `api/routes/cv/__init__.py` — подключить роут.
- [x] `tests/test_tailor_db.py`: фейковый writer — генерация (предложения, токены), ошибка
      провайдера/схемы, `superseded`, применение (вариант меняется, профиль нет), 409 базы и
      повторного применения, `rejected`, история, `stop_stale`, 409/422 без строки истории.
- [x] `uv run ruff check .`, `uv run ruff format .`, `uv run mypy`, `uv run lint-imports` —
      зелёные.

## 5. Фронтенд

- [x] `frontend/src/api/types/cvTailor.ts` — типы адаптации и предложений (узкие варианты
      `before`/`after`).
- [x] `frontend/src/api/hooks/cv.ts`: `useCvAdaptations`, `useCvAdaptation`,
      `useGenerateCvAdaptation`, `useApplyCvAdaptation`; ключи и инвалидация `['cv']`.
- [x] `components/cv/TailorDiff.tsx`: текст (`diffWords`), стек/состав (`−`/`+`), порядок
      (два столбца), состояние/группы; полный текст в раскрытой строке.
- [x] `pages/CvTailorPage.tsx`: шапка, `SplitView` (слева генерация/история/предложения,
      справа вакансия), пресет, кнопки, `ItemAccordion` с чекбоксами, confirm-модалки,
      `QueryStatus`/`Alert`, 409, переход в редактор после применения.
- [x] `main.tsx`: маршрут `/cv/:id/tailor` до `/cv/:id`.
- [x] `CvVariantPage.tsx`: кнопка «Подстроить под вакансию» (только с вакансией; disabled при
      ошибках), ссылка.
- [x] `npx tsc -b && npx oxlint` — зелёные.

## 6. Проверки и документация

- [x] `uv run pytest` (с `VA_TEST_DATABASE_URL` для `db`) — зелёные.
- [x] Стенд: `python3 scripts/stand.py up -d .claude/worktrees/b80-cv-tailoring`; вручную —
      генерация, дифф, снятие галочки, применение, бейдж «правок: N», предпросмотр, история,
      повторная генерация (устаревшая), 409; `cleanup`.
- [x] `README.md`: возможности (адаптация резюме), статус спек, структура/настройки.
- [x] `specs/backlog.md`: B80 — закрыт ссылкой на 037.
- [x] `specs/001-vacancy-aggregator/tasks.md`: отметить закрытые задачи (если ведутся).
- [x] Спека 037 → `Implemented`; `tasks.md` отмечен.
- [x] PR в `main` (`gh pr create`).

## 7. Переработка после ревью (2026-11-23)

- [x] Текст предложения — дифф двумя колонками `AlignedDiff` вместо `diffWords` (ломал кириллицу);
      у таблицы появились подписи «Было / Стало».
- [x] `domain/cv/compare.py`: `compare_with_overrides` — виртуальная правая сторона на базе
      варианта (без сохранения); `compare()` переиспользует общий сборщик ответа.
- [x] `tailor/service.py`: `_decided` (общая подготовка для применения, сравнения и превью),
      `compare`, `preview`; `apply` без изменения поведения.
- [x] API: `GET /api/cv/adaptations/{id}/compare?accepted=…`,
      `GET /api/cv/adaptations/{id}/preview?accepted=…`, `GET /api/cv/variants/{id}/base/pdf`.
- [x] Фронтенд: решения о правках подняты из строк в страницу; экран tailor повторяет сравнение
      (стороны, вкладки «Правки / Текст / Рядом»): «Правки» — первая, «Текст» — только TXT-дифф,
      «Только различия» по умолчанию; действия — в шапке; PDF — только справа («Вакансия / PDF»
      и «Сравнить PDF» с двумя превью); `CvPreview` в модалке ограничен по высоте.
      `SideSummary`/`SideIssues` и `PdfPair` — общие с `/cv/compare`.
- [x] `/cv/compare`: вкладка «PDF» с двумя превью; изменённые текстовые поля — пословная
      подсветка (`InlineTextDiff`, тот же токенизатор `linediff`).
- [x] Тесты: сравнение и превью принятых правок, пустой набор, неизвестные id, закрытая
      адаптация, PDF основы — `tests/test_tailor_db.py`.
- [x] Проверки: `ruff`, `mypy`, `lint-imports`, `pytest`, `tsc -b`, `oxlint`.
- [x] Спеки 037 и 032 обновлены; `CLAUDE.md` — правило не трогать стенд пользователя.

## 8. Правки после диагностики (2026-11-26)

- [x] `tailor/schema.py`: `Field(description=…)` у полей `RawSuggestion`; `company_id` — для
      компаний и достижений, `name` — навык или новая группа, и т. д.
- [x] `tailor/prompts/suggest.txt`: явный список «вид → поля»; тест сверяет его с `KINDS`.
- [x] `tailor/material.py`: проверки состояния учитывают показы/скрытия этого же ответа
      (текст + показ достижения в одном ответе, порядок по итоговому числу показанных).
- [x] `tailor/material.py`: поиск достижения по уникальному `achievement_id`, если `company_id`
      не указан.
- [x] `tailor/material.py`: `hidden_in_skills` — по `hide_in_skills` (с учётом скрытости навыка
      без упоминания по умолчанию), `not_in_groups` — навыки резюме вне групп; `_skill_state`
      считает так же.
- [x] `tests/test_tailor_validate.py`, `tests/test_tailor_material.py`: новые сценарии.
- [x] `uv run ruff check .`, `uv run ruff format --check src tests`, `uv run mypy`,
      `uv run lint-imports`, `uv run pytest tests/test_tailor_*.py` — зелёные. В полном
      `uv run pytest` 3 падения (`test_notification_context_db.py`, `test_notify_template.py`),
      они воспроизводятся на `main` и не связаны с веткой.
- [x] PR в `main` — #205 (`Closes #202`, `Closes #203`, `Closes #204`).

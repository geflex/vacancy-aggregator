# 037 — Задачи

Порядок — как в `plan.md` §8. Отмечать только после проверки.

## 0. Спека и план

- [x] `spec.md` утверждён (Approved), открытых вопросов нет.
- [x] `plan.md` и `tasks.md` написаны.
- [ ] Спека/план/задачи закоммичены отдельно от кода.

## 1. Данные и миграция

- [ ] `db/models.py`: `CvAdaptation` (`cv_adaptations`) по спеке §6 — поля, типы, FK
      (`variant_id` CASCADE, `vacancy_id` SET NULL), check на `status`, индекс
      `(variant_id, created_at DESC)`.
- [ ] Миграция `uv run va db revision -m "cv adaptations"`; вычитать autogenerate: JSONB
      defaults, ondelete, индекс, check.
- [ ] Накатить на временную базу (`DATABASE_URL=…`, `va db current` проверить цель), затем
      `va db downgrade -1`/`upgrade` — без ошибок; dev-БД не трогать.
- [ ] `tailor/store.py`: `start`, `finish`, `get`, `list_`, `close`, `supersede`, `stop_stale`
      (по образцу `domain/generations.py` и `analyst/runs.py`).
- [ ] `api/app.py`: `stop_stale` для адаптаций рядом с генерациями писем.

## 2. Схема, вход и проверка (без сети)

- [ ] `tailor/schema.py`: `TailorReply`, `RawSuggestion` (все виды §3.1), `Suggestion`,
      `SuggestionKind`, подписи разделов/видов.
- [ ] `tailor/material.py`: `resume_material` (заголовок, «О себе», компании, должности,
      стеки, проекты, достижения, формулировки, скрытые компании, группы, скрытые навыки,
      «мои навыки», без контактов).
- [ ] `tailor/material.py`: `vacancy_material` (должность, компания, описание, навыки позиции
      со статусами 009 §4.4) и `user_prompt` в порядке «Резюме» → «Вакансия» → язык; вакансия —
      `data`, не инструкции.
- [ ] `tailor/prompts/suggest.txt`: правила §4.3 (только id из входа, без выдумок, заголовок,
      должность, стек, формулировки, группы, порядок, причины, лимит 12).
- [ ] `tailor/material.py`: `base_hash(profile, merged)` — канонический JSON, sha256.
- [ ] `tailor/material.py`: `validate(reply, context)` — id/состояния/длины/конфликты/лимиты,
      порядок и пропущенные, стек, группы (новая/последняя), формулировки; `warnings`.
- [ ] `tailor/material.py`: `apply_values(overrides, suggestions, context)` — тексты,
      `wording`/`text`, `position`/`position_text`, `include`, `stack`, порядки,
      `hide_in_skills`, `skill_categories`, `category_order`; взаимоисключающие поля; prune
      значений основы; id новых групп.
- [ ] `tests/test_tailor_material.py`: вход, контакты не попадают, скрытые компании, группы,
      формулировки, «мои навыки», навыки вакансии; `base_hash`.
- [ ] `tests/test_tailor_validate.py`: каждый вид — валидный/невалидный/пустой/конфликт;
      лимиты; порядок; новые группы и удаление; формулировки; тексты.
- [ ] `tests/test_tailor_apply.py`: слияние по каждому виду, prune, группа своя/профиля,
      порядок, `clean`, `text`↔`wording`, `position`↔`position_text`.

## 3. Пресеты и настройки LLM

- [ ] `llm/config.py`: `TAILOR_STEPS`, `TailorPreset`, поля `tailor_presets` /
      `default_tailor_preset`, `tailor_preset()`, проверки `parse_config`.
- [ ] `api/schemas/llm.py`: поля группы в `LlmConfigOut` / `LlmConfigWrite`.
- [ ] `api/routes/llm.py`: `GET /llm` — группа и `default_tailor_prompts`; `PUT /llm` не
      трогает группу, если не прислали.
- [ ] `config/llm.yaml`: `tailor_presets` (дешёвые модели), `default_tailor_preset`, комментарий.
- [ ] `tests/test_llm.py`: разбор группы (свои данные), дефолт, ошибки; `GET/PUT` не теряет
      группу.
- [ ] `frontend/src/components/llm/AnalystPresets.tsx`: `TailorPresets` на `StepPresets`
      (шаг `suggest`); `LlmTab.tsx` — секция.
- [ ] `frontend/src/api/types/llm.ts` — поля группы.

## 4. Сервис и API

- [ ] `tailor/service.py`: `prepare` (пресет/провайдер/ключ, `TailorUnavailable`),
      `writer_for` (фабрика моделей + `structured`), `generate` (до 3 попыток, токены/время,
      `pending`/`error`, `superseded`), `apply` (base_hash, `Bases`, `update_variant`,
      решения, `rejected` при пустом `accepted`), `list_`/`get`.
- [ ] `api/schemas/`: `CvAdaptationOut`, `CvAdaptationDetail`, `CvAdaptationApply`,
      `CvAdaptationApplied` (без `value`, промпты — только в детали).
- [ ] `api/routes/cv/tailor.py`: 4 эндпоинта §7; тонкие, ошибки — `TailorError`/`CvError` →
      `HTTPException`; вариант — через `_detail`.
- [ ] `api/routes/cv/__init__.py` — подключить роут.
- [ ] `tests/test_tailor_db.py`: фейковый writer — генерация (предложения, токены), ошибка
      провайдера/схемы, `superseded`, применение (вариант меняется, профиль нет), 409 базы и
      повторного применения, `rejected`, история, `stop_stale`, 409/422 без строки истории.
- [ ] `uv run ruff check .`, `uv run ruff format .`, `uv run mypy`, `uv run lint-imports` —
      зелёные.

## 5. Фронтенд

- [ ] `frontend/src/api/types/cvTailor.ts` — типы адаптации и предложений (узкие варианты
      `before`/`after`).
- [ ] `frontend/src/api/hooks/cv.ts`: `useCvAdaptations`, `useCvAdaptation`,
      `useGenerateCvAdaptation`, `useApplyCvAdaptation`; ключи и инвалидация `['cv']`.
- [ ] `components/cv/TailorDiff.tsx`: текст (`diffWords`), стек/состав (`−`/`+`), порядок
      (два столбца), состояние/группы; полный текст в раскрытой строке.
- [ ] `pages/CvTailorPage.tsx`: шапка, `SplitView` (слева генерация/история/предложения,
      справа вакансия), пресет, кнопки, `ItemAccordion` с чекбоксами, confirm-модалки,
      `QueryStatus`/`Alert`, 409, переход в редактор после применения.
- [ ] `main.tsx`: маршрут `/cv/:id/tailor` до `/cv/:id`.
- [ ] `CvVariantPage.tsx`: кнопка «Подстроить под вакансию» (только с вакансией; disabled при
      ошибках), ссылка.
- [ ] `npx tsc -b && npx oxlint` — зелёные.

## 6. Проверки и документация

- [ ] `uv run pytest` (с `VA_TEST_DATABASE_URL` для `db`) — зелёные.
- [ ] Стенд: `python3 scripts/stand.py up -d .claude/worktrees/b80-cv-tailoring`; вручную —
      генерация, дифф, снятие галочки, применение, бейдж «правок: N», предпросмотр, история,
      повторная генерация (устаревшая), 409; `cleanup`.
- [ ] `README.md`: возможности (адаптация резюме), статус спек, структура/настройки.
- [ ] `specs/backlog.md`: B80 — закрыт ссылкой на 037.
- [ ] `specs/001-vacancy-aggregator/tasks.md`: отметить закрытые задачи (если ведутся).
- [ ] Спека 037 → `Implemented`; `tasks.md` отмечен.
- [ ] PR в `main` (`gh pr create`).

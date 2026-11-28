# 053 — Задачи

- **Спека:** [spec.md](spec.md) (Approved 2026-11-28) · **План:** [plan.md](plan.md)
- **Issue:** [#171](https://github.com/geflex/vacancy-aggregator/issues/171)
- Отмечать выполненные пункты `[x]`; незапланированное — в issue, не в задачи.
- **Вне скоупа:** #197 (порядок в контексте — отдельно), #169, #172/#173, #174, #175, #176,
  #199. Аналитик 025, дозаполнение 047, разбор ленты 052 не получают память и доп. сведения.

## 1. Данные и миграция

- [x] 1.1 `db/models.py`: `UserLlmContext` (одна строка `id=1`) с `memory`, `memory_enabled`,
      `profile_extra`, `usage`, `version`, `updated_at`; check `id = 1`, дефолты по спеке §5.
- [x] 1.2 `db/models.py`: `ck_chat_messages_kind` += `memory`, `profile_extra`.
- [x] 1.3 Миграция `va db revision -m "user llm context"` от головы `83d4788fbdf1`; вычитать
      autogenerate, проверить дефолты JSONB, constraint `id=1`, alter check constraint.
- [x] 1.4 Проверить downgrade на копии dev-БД (`stand.py up`), не на живой dev-БД.
- [x] 1.5 Тесты миграции/моделей: одна строка, default usage, check constraint, новые kind
      сообщений, каскады не затронуты.

## 2. Домен

- [x] 2.1 `domain/llm_context.py`: константы `MEMORY_CHARS=4000`, `PROFILE_EXTRA_CHARS=6000`,
      `DOCUMENT_MAX=100000`; `Usage`; `LlmContext`.
- [x] 2.2 `get(session)`: читает строку, создаёт пустую при отсутствии, без коммита.
- [x] 2.3 `update(...)`: проверка `version`, валидация `usage`, `version += 1`, `updated_at`.
- [x] 2.4 `effective_memory()` / `effective_profile_extra(key)`: `None` при выключенном/пустом,
      иначе обрезка до бюджета.
- [x] 2.5 Общий `clean(text, limit)` с пометкой «…(обрезано)»; `chat/context.py` использует его
      (или сохраняет свою обёртку).
- [x] 2.6 Ошибки `LlmContextStale` / `LlmContextInvalid`; `as_dict`.
- [x] 2.7 Тесты домена: создание/повторное чтение, версия, неверные ключи, очистка, обрезка,
      выключенная память.

## 3. API

- [x] 3.1 `api/schemas/llm_context.py`: `LlmContextUsage`, `LlmContextOut` (+ `limits`),
      `LlmContextWrite`.
- [x] 3.2 `api/routes/llm_context.py`: `GET /api/llm-context`, `PUT /api/llm-context`; 409 stale,
      422 длины/ключей; без sqlalchemy в роуте.
- [x] 3.3 `api/app.py`, `api/schemas/__init__.py`: подключить роутер и схемы.
- [x] 3.4 Тесты API: GET создаёт, PUT сохраняет и повышает версию, 409, 422, лимиты в ответе,
      пустой документ.

## 4. Контекст чата

- [x] 4.1 `chat/config.py`: `ContextBlock` += `profile-extra`; `CONTEXT_BLOCKS`;
      `RESERVED_IDS` += `memory`, `profile-extra`; `context` — до четырёх блоков.
- [x] 4.2 `chat/context.py`: `BLOCK_TITLES`, `BLOCK_EMPTY`, `BLOCK_ORDER`
      (`vacancy → resume → profile-extra → draft`), `BLOCK_LIMITS`.
- [x] 4.3 `chat/context.py`: блок памяти после блоков, текст с приоритетом текущих инструкций;
      `system_part`/`assemble` принимают `memory`.
- [x] 4.4 `Assembled`/`context_meta`: `memory` и `profile_extra` (`included`, `chars`,
      `truncated`).
- [x] 4.5 `chat/service.py`: читать `llm_context` один раз при подготовке текстового запроса;
      память — если включена и непустая; `profile-extra` — свободный чат при `usage.chats`,
      команда — если блок в `context` и `usage.chats`.
- [x] 4.6 `_prepare_letter`/`_prepare_tailor`/карточка `interview`: метаданные памяти и доп.
      сведений в `context` сообщения; ссылки на артефакты остаются.
- [x] 4.7 Тесты `tests/test_chat_context.py`: порядок, пустые/выключенные, обрезка, метаданные,
      `history:false`, свободный чат и команда.

## 5. Команды `/memory` и `/profile-extra`

- [x] 5.1 `chat/commands.py`: `MEMORY`, `PROFILE_EXTRA`, `BUILTIN`, строки в `help_text`.
- [x] 5.2 `chat/service.py::prepare`: обработка до user message; заметка `role=note`,
      `kind=memory|profile_extra`, `artifact={"target": ...}`; `Plan` с `seed`; без LLM.
- [x] 5.3 `stream_plan`: событие `{"open": target, "seed": seed}` перед `done`; seed не
      сохраняется в сообщении.
- [x] 5.4 `api/schemas/chat.py`: `ChatMessageOut.kind` += `memory`, `profile_extra`.
- [x] 5.5 Тесты: команды в общем и вакансионном чате, без резюме/пресета, нет user message, нет
      истории, `/help` перечисляет, зарезервированные id в `chat.yaml` отклоняются.
- [x] 5.6 Тест: заметка не попадает в `_turns`, не ломает активный лист и ветки.

## 6. Фича 015: сопроводительное

- [x] 6.1 `llm/prompt.py`: `user_prompt(..., memory=None, profile_extra=None)`; порядок
      резюме → вакансия → доп. сведения → язык → пожелания → память; блоки и приоритеты.
- [x] 6.2 `api/routes/llm.py`: читать `llm_context`, передавать при `usage.cover_letter`;
      `user_prompt` в записи уже сохраняет итог.
- [x] 6.3 `chat/service.py::_prepare_letter`: то же, метаданные в сообщении.
- [x] 6.4 `feed_review` не меняется: вызов без новых аргументов.
- [x] 6.5 Тесты `tests/test_llm.py`: порядок, пустые аргументы (байт-в-байт), память/доп.
      сведения, нет контактов; `tests/test_chat_context.py` — `/cl-write`.

## 7. Фича 037: адаптация

- [x] 7.1 `tailor/material.py::user_prompt(..., memory=None, profile_extra=None)`; порядок как
      в 015; правило «не добавлять факты»; structured output не меняется.
- [x] 7.2 `tailor/service.py::generate`: читать `llm_context` в сессии, передавать при
      `usage.tailor`; `user_prompt` в записи.
- [x] 7.3 `/cv-tailor` использует тот же сервис; метаданные в сообщении.
- [x] 7.4 Тесты `tests/test_tailor_material.py`, `tests/test_tailor_db.py`: порядок, пустые
      аргументы, тексты в `user_prompt`.

## 8. Фича 026: подготовка к интервью

- [x] 8.1 `interview/service.py::create`: читать `llm_context`; `memory` и `profile_extra` в
      `context` сессии при `usage.interview`; фиксация на момент создания.
- [x] 8.2 `interview/graph.py`: `State` += `memory`, `profile_extra`; state из `context`;
      `ask_messages` добавляет блоки после vacancy/experience/note.
- [x] 8.3 `grade` не получает память и доп. сведения.
- [x] 8.4 Frontend-тип `InterviewSession.context` дополнить.
- [x] 8.5 Тесты `tests/test_interview_graph.py`, `tests/test_interview_api.py`: порядок блоков,
      отсутствие в `grade`, сохранение и неизменность после правки документа.

## 9. Frontend: настройки и модалка

- [x] 9.1 `api/types/llmContext.ts`, экспорт; `api/llmContext.ts` (`useLlmContext`,
      `useSaveLlmContext`, ключи, 409).
- [x] 9.2 `components/memory/LlmContextModal.tsx`: `Textarea`, счётчик, seed, `useDiscardGuard`,
      409, плашка выключенной памяти.
- [x] 9.3 `components/memory/MemoryTab.tsx`: две карточки, предпросмотры, кнопки
      «Редактировать», выключатель и четыре `Switch`, пояснения, предупреждение о контактах.
- [x] 9.4 `pages/SettingsPage.tsx`: вкладка `memory`, скрыть общие кнопки сохранения,
      `onDirtyChange` в общий `useLeaveGuard`.
- [x] 9.5 `components/memory/MemoryHint.tsx` для 015/037/026.
- [x] 9.6 `npx tsc -b`, `npx oxlint`; проверить вкладку на стенде.

## 10. Frontend: чат

- [x] 10.1 `ChatWorkspace`: `BUILTIN` += `/memory`, `/profile-extra`; `problem()` — всегда
      доступны.
- [x] 10.2 Заметки `memory`/`profile_extra` — компактный блок (не `Card` в `Card`) с
      «Открыть»; модалка без seed.
- [x] 10.3 Поток: обработка `{open, seed}`, открытие модалки только для активного чата;
      после перезагрузки — не открывать.
- [x] 10.4 `ChatMessageView`: ветка для новых kind; строки памяти/доп. сведений в деталях;
      ссылки «Открыть генерацию»/«Открыть адаптацию».
- [x] 10.5 `api/types/chat.ts`: `ChatKind` += `memory`, `profile_extra`; `ChatEvent` +=
      `{open, seed}`; `ChatMessageDetail.context` дополнить.
- [x] 10.6 Проверить `/help`, плашки пустого чата, подсказку `/` и обрезку длинных строк.

## 11. Frontend: 015/037/026

- [x] 11.1 `CoverLetterGenerator`: `MemoryHint`.
- [x] 11.2 `CvTailorPage`: `MemoryHint`; `FoldCard` «Что ушло провайдеру» с
      `system_prompt`/`user_prompt`.
- [x] 11.3 `StartSessionModal`: `MemoryHint`.
- [x] 11.4 `InterviewSessionPage`: `FoldCard` «Память и доп. сведения» из `context`.
- [x] 11.5 Проверить, что без документов подсказки не показываются и экраны выглядят как раньше.

## 12. Тесты, гейты, стенд, документация

- [x] 12.1 `uv run ruff check .`, `uv run ruff format .`, `uv run mypy`,
      `uv run lint-imports` — зелёные.
- [x] 12.2 `uv run pytest` — зелёный; db-тесты на testcontainers или `VA_TEST_DATABASE_URL`.
- [x] 12.3 `npx tsc -b`, `npx oxlint` — зелёные.
- [x] 12.4 Живая проверка на стенде: миграция, команды в общем/вакансионном чате, модалка,
      следующий запрос, письмо, адаптация, сессия, детали, выключение/очистка; `cleanup`.
- [x] 12.5 Проверить, что аналитик, дозаполнение и разбор ленты не получают новые блоки.
- [x] 12.6 README: возможности, статус спек, команды, структура.
- [x] 12.7 `specs/README.md`: строка 053; статус Implemented после проверки.
- [x] 12.8 PR: `Closes #171`, ссылка на #197 как смежную, комментарий в issue.

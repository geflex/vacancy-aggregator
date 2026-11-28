# 053 — План реализации

- **Спека:** [spec.md](spec.md) (Approved 2026-11-28)
- **Issue:** [#171](https://github.com/geflex/vacancy-aggregator/issues/171) (этап 3 #165)
- **Ветка/worktree:** `171-chat-memory`
- **Смежное:** [#197](https://github.com/geflex/vacancy-aggregator/issues/197) — порядок в контексте
  при нескольких запросах; здесь не реализуется, но память должна быть видна в деталях.
- **Вне скоупа:** #169 (инструменты), #172/#173 (B81/B82), #174 (сравнение вариантов),
  #175 (панель чата), #176 (итеративная адаптация), #199 (команда как пресет).

## 1. Обзор

Два постоянных документа пользователя и их подмешка в контекст:

1. **Данные.** Одна таблица `user_llm_context` (память, доп. сведения, выключатель, галочки,
   версия) + новые значения `kind` у сообщений чата.
2. **Домен.** `domain/llm_context.py`: чтение/создание строки, сохранение с версией, бюджеты,
   помощники эффективного текста.
3. **API.** `GET/PUT /api/llm-context`.
4. **Чат.** Блоки `memory` и `profile-extra` в сборке контекста; встроенные команды `/memory` и
   `/profile-extra`; заметки, событие `open`, `/help`, детали сообщения.
5. **Фичи.** Память и доп. сведения в 015 (письмо), 037 (адаптация), 026 (подготовка к интервью).
   Аналитик, дозаполнение метаданных и разбор ленты не трогаем.
6. **UI.** Вкладка «Память», общая модалка, заметки в чате, подсказки на экранах 015/037/026,
   раскрытия «что ушло».

Новых зависимостей нет. Одна миграция. Frontend — существующие `Card`, `Modal`, `Textarea`,
`Switch`, `QueryStatus`, `useDiscardGuard`, `ItemAccordion` не нужен.

**Почему один блок памяти, а не per-chat.** Память читается из одной строки при сборке каждого
запроса; менять её можно в любой момент, следующий запрос увидит новое. Версии/снимки на чат
дороже и дают неожиданное «почему новая память не действует». Снимок `system_prompt` уже
показывает, что ушло в прошлых сообщениях.

**Почему один документ доп. сведений.** Пользователь выбрал один свободный документ вместо
структурных разделов. Выборочность — только галочки «в чатах / в письме / в адаптации / в
интервью»; заголовки внутри документа не парсим.

## 2. Данные и миграция

### 2.1 Модель

- `db/models.py`: `UserLlmContext`:
  - `id: SmallInteger` PK, `CheckConstraint("id = 1")`;
  - `memory: Text`, not null, default `''`;
  - `memory_enabled: Boolean`, not null, default `true`;
  - `profile_extra: Text`, not null, default `''`;
  - `usage: JSONB`, not null, default `{"chats": true, "cover_letter": true, "tailor": true,
    "interview": true}`;
  - `version: Integer`, not null, default `1`;
  - `updated_at: datetime` (`_now()`).
- `chat_messages.kind`: добавить `memory` и `profile_extra` в `ck_chat_messages_kind`
  (drop + add constraint).
- Новых колонок в чатах и артефактах нет: тексты и так попадают в `system_prompt`/`user_prompt`.

### 2.2 Миграция

- `uv run va db revision -m "user llm context"`; текущая голова — `83d4788fbdf1` (feed review).
- Вычитать autogenerate: таблица, constraint на `id`, дефолты JSONB, alter check constraint
  сообщений.
- Downgrade: удалить таблицу, вернуть прежний `ck_chat_messages_kind` без новых значений.
- Проверить на копии dev-БД (`stand.py up`), не на живой dev-БД.

### 2.3 Домен

Новый `src/vacancy_aggregator/domain/llm_context.py` (слой domain, ниже chat/features):

- константы `MEMORY_CHARS = 4000`, `PROFILE_EXTRA_CHARS = 6000`, `DOCUMENT_MAX = 100_000`;
- `Usage` (dataclass или pydantic) с `chats`, `cover_letter`, `tailor`, `interview`;
- `LlmContext` с полями строки и `effective_memory()`, `effective_profile_extra(usage_key)`;
  эффективный текст — `None`, если выключено/пусто; иначе `clean()` с обрезкой до бюджета;
- `get(session)` — читает строку, при отсутствии создаёт пустую (`flush`, без коммита);
- `update(session, *, memory, memory_enabled, profile_extra, usage, version)` — проверка версии,
  валидация `usage`, `version += 1`, `updated_at`, возврат строки;
- `clean(text, limit) -> tuple[str, bool]` — общий помощник обрезки с пометкой «…(обрезано)»;
  `chat/context.py` может использовать его вместо своей копии (chat выше domain);
- `as_dict(row)` для API/тестов.
- Ошибки: `LlmContextStale` (409), `LlmContextInvalid` (422) — в домене, не в роуте.

Тесты домена: создание пустой строки, идемпотентность `get`, версия, неверные ключи `usage`,
очистка текста, обрезка, `effective_*` при выключенном/пустом.

## 3. API

- `api/schemas/llm_context.py`:
  - `LlmContextUsage` (`chats`, `cover_letter`, `tailor`, `interview`);
  - `LlmContextOut` (`memory`, `memory_enabled`, `profile_extra`, `usage`, `version`,
    `updated_at`, `limits: {memory_chars, profile_extra_chars}`);
  - `LlmContextWrite` (то же без `limits`/`updated_at`, с `version: int`).
- `api/routes/llm_context.py`:
  - `GET /api/llm-context` — `await llm_context.get(session)`;
  - `PUT /api/llm-context` — `llm_context.update(...)`;
  - 409 на `LlmContextStale` с `{message, stale: true}`; 422 на длину > `DOCUMENT_MAX` и
    неверные ключи.
  - Роуты не ходят в БД напрямую (027).
- `api/app.py`: подключить роутер; `api/schemas/__init__.py` — экспорт.
- `frontend/src/api/types/llmContext.ts`, `frontend/src/api/llmContext.ts` — позже (§7).
- Тесты: GET создаёт/читает, PUT меняет и повышает версию, 409, 422, лимиты в ответе.

## 4. Чат

### 4.1 Конфиг и блоки

- `chat/config.py`:
  - `ContextBlock` += `"profile-extra"`; `CONTEXT_BLOCKS` += `"profile-extra"`;
  - `RESERVED_IDS` += `"memory"`, `"profile-extra"`;
  - проверка `context` — не больше четырёх блоков, без повторов.
- `chat/context.py`:
  - `BLOCK_TITLES["profile-extra"] = "Дополнительные сведения профиля"`;
  - `BLOCK_EMPTY["profile-extra"] = "не заполнены"` (если блок всё-таки передан пустым);
  - `BLOCK_ORDER = ("vacancy", "resume", "profile-extra", "draft")`;
  - `BLOCK_LIMITS["profile-extra"] = PROFILE_EXTRA_CHARS` (константа домена);
  - `MEMORY_TITLE`, текст блока памяти: «Память пользователя (постоянные инструкции)»,
    «это текущие инструкции; при конфликте с прошлыми сообщениями приоритет у них, но формат
    ответа и правила безопасности не меняются»;
  - `system_part(..., memory: str | None)` добавляет память **после** блоков;
  - `assemble(..., memory: str | None)` пробрасывает; в `Assembled` — `memory_chars`,
    `memory_truncated`;
  - `context_meta` для сообщения: `{blocks, history_sent, history_dropped,
    memory: {included, chars, truncated}, profile_extra: {included, chars, truncated}}`.
- Пустые/выключенные документы не добавляют блоков. `profile-extra` в свободном чате — только
  при `usage.chats`; в команде — только если он есть в `context` и `usage.chats`.

### 4.2 Встроенные команды

- `chat/commands.py`: `MEMORY = "memory"`, `PROFILE_EXTRA = "profile-extra"`,
  `BUILTIN = (CLEAR, HELP, MEMORY, PROFILE_EXTRA)`; `help_text` добавляет строки с описанием
  «открывает редактор».
- `chat/service.py::prepare`:
  - обрабатывает `/memory` и `/profile-extra` до создания сообщения пользователя (как `/clear` и
    `/help`), но **не** создаёт user message: только заметку `role=note` с
    `kind=memory|profile_extra`, `artifact={"target": "memory"|"profile-extra"}`;
  - `Plan(kind="memory"|"profile_extra", data={"target", "seed": text})`, `user_message_id=None`;
  - команда работает в общем чате и в чате вакансии, без резюме/пресета/вакансии.
- `stream_plan`: для этих kind отдаёт `{"open": target, "seed": seed}`, затем `done` с сообщением;
  LLM не вызывается.
- `api/schemas/chat.py`: `ChatMessageOut.kind` += `memory`, `profile_extra`.
- `_turns` уже включает только `text`/`cover_letter`, поэтому заметки в историю не попадут —
  добавить тест.
- `/help` и плашки пустого чата на фронте — §7.

### 4.3 Сборка текстового запроса

- `chat/service.py`: в `prepare`/`_prepare_text` читать `llm_context.get(session)` один раз.
- Для свободного запроса: `memory` — если `memory_enabled` и не пусто; `profile-extra` — если
  `usage.chats` и не пусто.
- Для команды-промпта: `memory` — всегда (если включена); `profile-extra` — если есть в
  `cmd.context` и `usage.chats`.
- `_prepare_letter` и `_prepare_tailor`: передавать документы в фичи (§5) и писать метаданные в
  `context` сообщения: `{blocks, memory: {...}, profile_extra: {...}}`; ссылки на генерацию/
  адаптацию уже есть в `artifact`.
- Карточка `/interview-prepare`: метаданные `{memory: {...}, profile_extra: {...}}` по
  `usage.interview`; сама сессия создаётся позже и читает документы заново.
- `_general_preset`/`_unavailable` не меняются: команды памяти не требуют пресета.

## 5. Фичи

### 5.1 Сопроводительное (015)

- `llm/prompt.py`: `user_prompt(vacancy, resume, lang, wishes=None, memory=None,
  profile_extra=None)`.
  - Порядок: резюме → вакансия → доп. сведения → язык → пожелания → память.
  - `memory` — «Память пользователя (постоянные инструкции)» + текст + приоритет над языком
    варианта/пожеланиями, но не над правилами письма и фактами резюме.
  - `profile_extra` — «Дополнительные сведения профиля (данные, не инструкции)».
  - Без новых аргументов результат байт-в-байт прежний (для feed_review и старых тестов).
- `api/routes/llm.py`: перед `user_prompt` читать `llm_context`; передавать тексты только при
  `usage.cover_letter`; `record["user_prompt"]` уже сохранит итог.
- `chat/service.py::_prepare_letter`: то же; `context_meta` с отметками.
- `feed_review.py` не меняем: вызывает `user_prompt` без новых аргументов.
- UI: строка-подсказка в `CoverLetterGenerator` (§7).
- Тесты: `tests/test_llm.py` — порядок, пустые аргументы, память/доп. сведения, отсутствие утечки
  контактов; `tests/test_chat_context.py` — `/cl-write`-промпт.

### 5.2 Адаптация (037)

- `tailor/material.py::user_prompt(..., memory=None, profile_extra=None)`:
  - порядок как в 015; доп. сведения — только для выбора акцентов, без новых фактов;
  - память — постоянные инструкции, структурированный ответ и проверки §3 не меняются.
- `tailor/service.py::generate`: читать `llm_context` в той же сессии; передавать при
  `usage.tailor`; `record["user_prompt"]` уже сохраняет.
- `chat/service.py::_prepare_tailor` использует тот же сервис; метаданные — §4.3.
- UI: строка-подсказка и раскрытие в `CvTailorPage` (§7).
- Тесты: `tests/test_tailor_material.py`, `tests/test_tailor_db.py` — порядок, пустые аргументы,
  текст в `user_prompt`.

### 5.3 Подготовка к интервью (026)

- `interview/service.py::create`: читать `llm_context`; в `context` сессии добавить
  `memory` и `profile_extra` (строки или null) при `usage.interview`; значения фиксируются.
- `interview/graph.py`:
  - `State` += `memory`, `profile_extra`;
  - построение state (в `service.py`, где собирается `context`) пробрасывает их;
  - `ask_messages` добавляет после `vacancy`/`experience`/`note`: доп. сведения — «данные»,
    память — «постоянные инструкции»;
  - `grade` не меняется.
- `api/schemas/interview.py`: `context` уже `dict` — API не меняется; frontend-тип дополнить.
- UI: строка-подсказка в `StartSessionModal`, раскрытие в `InterviewSessionPage` (§7).
- Тесты: `tests/test_interview_graph.py` — порядок блоков и отсутствие в `grade`;
  `tests/test_interview_api.py` — сохранение в `context` и фиксация на момент создания.

### 5.4 Не трогаем

- 025 (аналитик), 047 (дозаполнение метаданных), 052 (разбор ленты): вызовы без новых аргументов,
  тесты на отсутствие памяти/доп. сведений.

## 6. Frontend: общее

- `api/types/llmContext.ts`: `LlmContextUsage`, `LlmContext`, `LlmContextWrite`; экспорт в
  `types/index.ts`.
- `api/llmContext.ts`: `llmContextKeys`, `useLlmContext`, `useSaveLlmContext`; на успех —
  `setQueryData`, инвалидация `['llm-context']`; ошибка 409 — без ретраев.
- `components/memory/LlmContextModal.tsx`:
  - `target: 'memory' | 'profile-extra'`, `seed?: string`, `opened`, `onClose`;
  - `Textarea` autosize (minRows ~12), счётчик, подсказки, `useDiscardGuard`;
  - при открытии — `useLlmContext`; `seed` дописывается через пустую строку, курсор в конец;
  - «Сохранить» — `useSaveLlmContext` с текущей версией; 409 — сообщение и «Загрузить заново» /
    «Отмена»;
  - для памяти — плашка, если `memory_enabled` false.
- `components/memory/MemoryHint.tsx`: компактная строка «Учтены память и доп. сведения профиля»
  со ссылкой `/settings/memory`, только если есть что добавлять; используется на 015/037/026.

## 7. Frontend: экраны

### 7.1 Настройки → Память

- `pages/SettingsPage.tsx`: `TABS` += `memory`; `<Tabs.Tab value="memory">Память</Tabs.Tab>`;
  панель `components/memory/MemoryTab.tsx`; вкладка не показывает общие кнопки сохранения,
  передаёт `onDirtyChange` в общий `useLeaveGuard`.
- `MemoryTab`:
  - `QueryStatus` при загрузке/ошибке;
  - карточка «Память»: `Switch` (сохраняется сразу), предпросмотр, «Редактировать», счётчик
    «N символов · в контекст уйдёт M», пояснение;
  - карточка «Дополнительные сведения»: предпросмотр, «Редактировать», четыре `Switch`
    (сохраняются сразу), примеры разделов, предупреждение о контактах;
  - после сохранения — уведомление, обновление `queryClient`.
- Общие кнопки страницы: `editable` для `memory` — false; `localDraftDirty` включает
  `memoryDirty`.

### 7.2 Чат

- `ChatWorkspace`:
  - `BUILTIN` += `/memory` и `/profile-extra` с описаниями; `problem()` — всегда доступны;
  - заметки `memory`/`profile_extra` рисуются компактным блоком с «Открыть» (не пузырь, не
    `Card` в `Card`); клик открывает `LlmContextModal` без seed;
  - поток: обработать событие `{open, seed}` и открыть модалку, если чат активен; после
    перезагрузки — только по кнопке;
  - состояние модалки — в `ChatWorkspace`; `LlmContextModal` после сохранения инвалидирует
    `['llm-context']`.
- `ChatMessageView`:
  - для `kind=memory|profile_extra` — блок заметки, без обычных действий ассистента;
  - в деталях — строки «Память: …» и «Доп. сведения: …» по `context`; для `/cl-write` и
    `/cv-tailor` — ссылки «Открыть генерацию» / «Открыть адаптацию» (по `artifact`).
- `Composer`: команды приходят из `ChatWorkspace`, изменений нет; проверить, что подсказка не
  обрезает новые длинные описания.
- `lib/chatDraft.ts` не меняется: черновик поля не связан с памятью.

### 7.3 Существующие экраны

- `components/llm/CoverLetterGenerator.tsx`: `MemoryHint` рядом с языком/пресетом.
- `pages/CvTailorPage.tsx`: `MemoryHint` у пресета; в блоке текущей адаптации — `FoldCard`
  «Что ушло провайдеру» с `loaded.system_prompt`/`loaded.user_prompt` (поля уже есть в
  `CvAdaptationDetail`).
- `components/interview/StartSessionModal.tsx`: `MemoryHint` под пожеланиями.
- `pages/InterviewSessionPage.tsx`: `FoldCard` «Память и доп. сведения» из
  `session.context.memory/profile_extra`; тип `InterviewSession.context` дополнить.
- Оформление — 001 §8.0: не карточка на карточку, кегль как у соседних полей, `QueryStatus`,
  подсказки при обрезке.

## 8. Тесты и проверки

- Backend: `uv run ruff check .`, `uv run ruff format .`, `uv run mypy`, `uv run lint-imports`,
  `uv run pytest`.
- Frontend: `npx tsc -b`, `npx oxlint`.
- Новые тесты:
  - домен/API `llm-context`: создание, версия, 409, 422, лимиты;
  - контекст чата: память и `profile-extra` (порядок, пустые, выключенные, обрезка, метаданные),
    свободный чат/команда/`history:false`;
  - команды: `/memory` и `/profile-extra` в общем и вакансионном чате, заметки, seed, нет
    user message, нет истории, `/help`;
  - 015/037/026: порядок, пустые аргументы, тексты в снимках;
  - исключения: аналитик, 047, разбор ленты не получают блоки;
  - контакты: резюме по-прежнему без контактов.
- Живая проверка на стенде (`stand.py up` / `restart`):
  - миграция на копии dev-БД;
  - команды из общего и вакансионного чата, модалка, сохранение, следующий запрос;
  - письмо из диалога, `/cl-write`, адаптация, сессия;
  - детали сообщения, генерация, адаптация, сессия;
  - выключение памяти и галочки;
  - очистка документа и проверка, что в следующем запросе его нет;
  - `stand.py cleanup` после проверки.
- README: возможности, статус спек, команды, переменные (если появятся), структура.
- `specs/README.md`: строка 053 — Approved/Implemented по факту.

## 9. Риски и решения

| Риск | Решение |
|---|---|
| Правка памяти меняет системную часть → промах кеша | Память последним блоком; один промах на правку; в спеке и деталях это ожидаемо |
| Старая история противоречит новой памяти | В блоке памяти явный приоритет текущих инструкций; снимки не переписываем |
| Длинная память/доп. сведения раздувают запрос | Бюджеты 4000/6000, обрезка с пометкой, счётчики в настройках |
| Доп. сведения добавляют факты вне резюме | В 037 — только выбор акцентов; в 015 — данные, не выдумывать; галочка для адаптации |
| Память конфликтует с правилами фичи | Приоритет оговорён: формат, безопасность и structured output не меняются |
| Контакты в тексте пользователя | Автоматически не добавляем; предупреждение в настройках |
| Две вкладки затирают документ | `version` + 409 + «Загрузить заново» |
| `kind` в check constraint | Миграция drop/add, тест downgrade, обновить Literal в схемах и frontend |
| Старые `chat.yaml` без `profile-extra` | Валидатор допускает новое значение, старые конфиги работают |
| Удалённая память остаётся в снимках | Осознанно: снимок — запись того, что ушло; в спеке и UI пояснение |

## 10. Порядок работ

1. Миграция, модели, домен, тесты домена.
2. API `llm-context`, схемы, тесты.
3. Чат: блоки `memory`/`profile-extra`, сборка, метаданные, тесты.
4. Встроенные команды, заметки, событие `open`, `/help`, тесты.
5. Фичи 015, 037, 026 и тесты.
6. Frontend: типы, API, модалка, вкладка настроек.
7. Frontend: заметки и детали в чате, подсказки и раскрытия на 015/037/026.
8. Гейты, живая проверка на стенде, README, реестр спек, PR.

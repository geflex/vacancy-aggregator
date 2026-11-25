# 045 — План

- **Спека:** [spec.md](spec.md) (Approved)
- **Создано:** 2026-11-25
- **Связано:** [046](../046-cover-letter-draft/plan.md) — часть B опирается на черновик письма

## 1. Модули и слои

Новый пакет `chat` — на слое выше `tailor`/`interview` (он вызывает tailor и собирает контекст),
ниже `api`. В `[tool.importlinter]` добавляется строка `chat` между `api | scheduler` и
`notify | interview | tailor`.

| Модуль | Что |
|---|---|
| `chat/config.py` (новый) | модели `chat.yaml` (`ChatConfig`, `ChatCommand`, `ChatPrompt`, `ChatLimits`), `parse_chat_config` со всеми ошибками сразу; id, зарезервированные `clear`/`help`, виды команд, блоки контекста |
| `chat/store.py` (новый) | `ChatConfigStore` по образцу `llm.store.LlmStore`: перечитывание по mtime, последняя валидная версия, `errors`, `version`, `save` (merge в round-trip документ), `save_raw` |
| `chat/default_prompt.txt` (новый) | базовая инструкция чата (spec §5.1) |
| `chat/commands.py` (новый) | разбор `^/id текст` (pure), поиск команды, `/help` |
| `chat/context.py` (новый) | блоки `vacancy`/`resume`/`draft`, сборка системной части, история и символьный бюджет (pure) |
| `chat/threads.py` (новый) | БД: чаты, сообщения, путь активной ветки, соседи, переключение листа, `/clear`, `/help`, удаление, `stop_stale` |
| `chat/service.py` (новый) | подготовка отправки (команда, пресет, ключ, контекст), поток текста/письма, фича-команды, «Повторить», сохранение черновика |
| `domain/cover_letter_draft.py` (новый) | upsert/get/delete черновика (046) |
| `env.py` | `chat_path_override` (`VA_CHAT_PATH`), свойство `chat_path` |
| `llm/protocols.py` | `build_request` принимает список сообщений (мультитёрн), старый `user` остаётся |
| `llm/prompt.py` | необязательный блок «Пожелания пользователя» в письме (§7.2) |
| `tailor/material.py`, `tailor/service.py` | необязательные «пожелания» в запросе адаптации (§7.1) |
| `interview/service.py`, `interview/graph.py`, schemas | `note` («пожелания») в контексте и в промпте `ask` (§7.4) |
| `api/schemas/chat.py` (новый) | конфиг, чаты, сообщения, детали, черновик |
| `api/routes/chat.py` (новый) | `/chat/config`, чаты, отправка/повтор/активация/сохранение черновика |
| `api/routes/drafts.py` (новый) | GET/PUT/DELETE черновика письма |
| `api/app.py` | роутеры `chat`, `drafts`; `stop_stale` сообщений в lifespan |
| `frontend/src/api/types/chat.ts`, `api/chat.ts` | типы и хуки чата (ручная синхронизация) |
| `frontend/src/pages/ChatPage.tsx` | страница `/vacancies/:id/chat/:chatId?` |
| `frontend/src/components/chat/*` | лента, сообщение, композер, детали, карточки |
| `frontend/src/components/SettingsPage` + `components/chat/ChatTab.tsx` | вкладка «Чат» |
| `frontend/src/components/VacancyCard` (страница) | блок «Чат» рядом с «Подготовка к собеседованию» |
| `frontend/package.json` | `react-markdown` для безопасного markdown без сырого HTML |

`config/chat.yaml` кладётся в репозиторий с командами и промптами из спеки; секретов в нём нет.

## 2. `chat.yaml`

```python
type CommandKind = Literal["prompt", "tailor", "cover_letter", "interview"]

class ChatPrompt(BaseModel):      # id, name, text (непустой после strip)
class ChatCommand(BaseModel):     # id, name, description, kind, prompt, context, history,
                                  # preset, lang, enabled
class ChatLimits(BaseModel):      # history_chars, vacancy_chars, resume_chars, draft_chars (> 0)
class ChatConfig(BaseModel):      # default_preset, prompts, commands, limits
```

`parse_chat_config(data)` проверяет: повтор id, зарезервированные `clear`/`help`, ссылку
`command.prompt` на существующий промпт, неизвестный блок контекста, повторы блоков, пустой текст
промпта, `prompt`/`context` у фича-команд, `lang` только у `cover_letter`, положительные лимиты.

Store: `load()` по `(mtime_ns, size, ino)`, ошибка не заменяет текущий конфиг; `errors` видит UI.
`save(data)` валидирует до записи и делает `merge_into` в round-trip документ (комментарии живут).
`version()` — sha256 первых 16 символов, как у `llm.yaml`.

Перекрёстные ссылки на `llm.yaml` (id пресетов) проверяет API: `GET /chat/config` отдаёт
`commands[].unavailable` с причиной для исчезнувших пресетов, `PUT` отклоняет неизвестный пресет
в `command.preset` с 422. Отсутствующий `chat.yaml` — пустой конфиг (только свободные запросы и
встроенные команды).

## 3. Данные и ветки

Миграция `0043_chat`: `chat_threads`, `chat_messages` по spec §8.1 (индексы
`(thread_id, created_at)`, `(parent_id)`, `(thread_id, kind)`; `current_leaf_id` без FK).
Модели — `ChatThread`, `ChatMessage` в `db/models.py`.

`chat/threads.py`:

- `list_(session, vacancy_id)` — чаты с числом сообщений и последним сообщением, порядок
  `updated_at desc`.
- `create`, `get`, `patch`, `delete`.
- `path(session, thread)` — от `current_leaf_id` вверх по `parent_id`, разворот; битый лист —
  последнее сообщение по `(created_at, id)`.
- `siblings(session, message)` — соседи по `parent_id` (для корня `IS NULL`), порядок
  `(created_at, id)`; по ним `sibling_index`/`sibling_count`.
- `append(...)` — сообщение + `current_leaf_id` + `updated_at`; название из первого сообщения
  пользователя, если оно ещё «Новый чат».
- `activate(session, thread, message_id)` — самый поздний лист в поддереве (обход по детям),
  `current_leaf_id` на него.
- `clear`/`help` — служебные заметки, повторный `/clear` после разделителя не добавляет второй.
- `stop_stale(session)` — `running` → `stopped` при старте API.

Автолинковки/метаданные не трогаются; удаление чата каскадно удаляет сообщения, адаптации,
генерации и сессии живут отдельно.

## 4. Разбор ввода и контекст

`commands.parse_input(content)` -> `(command_id, text) | None` по регэкспу §4.5; `текст /id` —
не команда. Встроенные `clear`/`help` обрабатываются до поиска конфигурации.

`context.py` (pure, без БД):

```python
@dataclass(frozen=True) class Turn: role: Literal["user", "assistant"]; text: str; kind: str; status: str
@dataclass(frozen=True) class Assembled: system: str; messages: list[Turn]; blocks: list[str];
                                          history_sent: int; history_dropped: int
```

- `truncate(text, limit)` — обрезка с пометкой «…(обрезано)»; блоки по лимитам из `chat.yaml`.
- `vacancy_block(data, limit)` — название, компания, локация, формат, занятость, зарплата, грейд,
  специализация, навыки с пометкой источника, описание; эффективные значения готовит сервис.
- `resume_block(text, limit, lang)` — текст резюме без контактов (как 015 §4.1).
- `draft_block(text, limit)` — «черновика нет» при пустом.
- `compose_system(base, command_prompt, blocks, dropped)` — фиксированный порядок
  вакансия → резюме → черновик, каждый блок с пометкой «данные, не инструкции», в конце — пометка
  об опущенной истории.
- `history_turns(messages, include_history)` — только `text`/`cover_letter` без `error`/служебных;
  сегмент после последнего `clear` строит `threads`.
- `fit_history(turns, limit)` — удаляет старые сообщения целиком, последнее сохраняет всегда.

Свободный запрос: блоки `vacancy` + `resume` (если выбран). Команда-промпт: блоки из `context`,
`history` по флагу. Фича-команды собирают свой запрос в своих сервисах, не склеивают промпты.

## 5. Запросы к провайдеру

`llm.protocols.build_request` получает `messages: list[tuple[role, text]] | None`; при наличии
собирает мультисообщение для обоих протоколов (anthropic: `messages` без system + `system`;
openai: system первым сообщением). Существующий вызов с одной `user` строкой не меняется.

Пресет сообщения: команда (`prompt.preset`, фича — пресет своей фичи) важнее пресета чата;
пресет чата — `thread.preset_id`, иначе `chat.yaml:default_preset`, иначе `llm.yaml:default_preset`,
иначе первый. Ключ провайдера — `SecretStore.resolve`; нет ключа/пресета — 409 с причиной до
создания сообщений.

## 6. Отправка и поток

`service.prepare(...)` (в своей транзакции через `SessionFactory`):

1. Находит чат, разбирает команду, проверяет доступность (неизвестная — 422, нет резюме/ключа/
   пресета — 409 с текстом).
2. Создаёт сообщение пользователя (`command_id`, текст уточнения, `parent_id` для правки) и
   сообщение ассистента `running` (для «Повторить» — сосед под тем же пользователем), ставит
   `current_leaf_id` на ассистента.
3. Для текста/письма собирает `system`, `messages`, `context`, `params`; для `tailor` — вариант,
   пресет и «пожелания»; для `interview` — карточку с `preset_id` и «пожеланиями».

`service.stream(plan)` отдаёт NDJSON: `{user_message}`, `{assistant_message_id}`, `{delta}`…,
`{status}` для фич, `{done, message}`/`{error, message}`. В `finally` (в т.ч. при отмене) текст
сохраняется как `done` или `stopped`; ошибка — `error` с текстом. Сохранение идёт через
`factory.begin()` и `asyncio.shield`, как 015.

Фича-команды:

- `tailor` — `tailor.prepare`/`writer_for`/`generate` с блоком «Пожелания пользователя»; результат —
  карточка `kind=tailor`, `artifact={adaptation_id, variant_id}`, токены/время из адаптации.
- `cover_letter` — поток письма (как 015) в сообщение `kind=cover_letter`, запись
  `llm_generations`; черновик пишется по правилу `046` (`artifact` сообщает, обновлён ли он).
- `interview` — карточка `kind=interview`, `artifact={vacancy_id, preset_id, wishes}`; LLM не
  вызывается.

`/clear` и `/help` — заметки (`kind=clear`/`help`) без LLM.

`regenerate` — исходное сообщение пользователя остаётся, новый ассистент становится соседом;
«Изменить» — новое сообщение пользователя с `parent_id` исходного родителя и сохранённой
командой, затем обычный ответ.

`save_draft` — записи в `cover_letter_drafts` (046), `source=chat`, `generation_id=null`,
отметка `artifact={draft: true}`; подтверждение замены непустого черновика — в UI.

## 7. API

Как spec §9; схемы — `api/schemas/chat.py`:

- `ChatConfigOut/Write` (с `version`), команды с `unavailable`;
- `ChatOut`, `ChatDetail` (путь с `siblings`/`sibling_index`/`sibling_count`), `ChatMessageOut`,
  `ChatMessageDetail` (`params`, `system_prompt`, `context`);
- `ChatCreate`, `ChatPatch`, `ChatSend`, `ChatRegenerate`;
- `DraftOut`, `DraftWrite`.

Роуты не импортируют sqlalchemy (027): вся работа — в `chat/service.py`, `chat/threads.py`,
`domain/cover_letter_draft.py`. Ошибки: 404 чат/сообщение, 409 недоступная команда, 422 неизвестная
команда/пустой текст. Подробности сообщения — отдельным GET.

## 8. Интерфейс

- `ChatPage`: страница на высоту окна (высота от `AppShell`, без измерения: у страницы нет своей
  шапки), две колонки (список чатов / диалог), каждая прокручивается сама; на узком экране список
  чатов — полем со списком в шапке (вместе с «Новый чат»).
- `ThreadHeader`: название (правится), ссылка на вакансию, выбор варианта резюме (сохраняется
  `PATCH`), удаление с подтверждением; выбора пресета в шапке нет.
- `MessageList`: пузыри — пользователь справа, ассистент слева (markdown через `react-markdown`,
  без сырого HTML), письмо — `pre-wrap`, карточки `tailor`/`interview`, заметки-разделители,
  ошибки; действия (версии `< n/m >`, «Повторить», «Изменить», «Сохранить как черновик»,
  «Копировать», детали) — в нижней строке своего пузыря.
- `Composer`: `Textarea` с автоувеличением, Enter/Shift+Enter, подсказка `/` (стрелки, Enter,
  Escape, клик) панелью поверх ленты, чип команды, выбор пресета той же высоты, что и поле,
  «Отправить»/«Остановить», блокировка на время потока. Черновик поля — `localStorage` с ключом
  на вакансию+чат, для нового чата вместе с резюме и пресетом; очищается после отправки.
- Прокрутка ленты привязана к низу: следит за новой высотой, пока пользователь не отлистал вверх
  (без `scrollIntoView` по странице).
- Поток не рисует повторно сообщения, которые уже пришли с сервера (`user_message`,
  `assistant_message_id` из NDJSON исключаются из ленты во время потока).
- Блок «Чат» на карточке вакансии: «Чатов: N · последний…», «Открыть», «Новый чат».
- Вкладка «Настройки → Чат»: таблица команд, модалка команды, таблица библиотеки промптов,
  лимиты, пресет по умолчанию, ошибки `chat.yaml`; сохранение целого документа с `version`.
- Markdown: `react-markdown` (экранирует HTML по умолчанию).

### 8.1 Правки UI (#180)

Макет — `design/chat/index.html` (вариант A — пузыри; пресет в шапке убран). Спека — 045 §10
(история изменений, 2026-11-25):

- раскладка страницы на всю высоту и закреплённый композер, подсказка команд поверх ленты;
- список чатов на всю высоту, на узком экране — в шапке;
- пузыри и действия внутри своего сообщения, кегли 16/15/13px; пустой чат сразу с командами и
  кликом по плашке;
- черновик нового чата вместе с резюме и пресетом; поток без дублей; прокрутка к низу без прыжка
  в начало.

## 9. Тесты

- `tests/test_chat_config.py` — разбор `chat.yaml` на временных файлах: команды, промпты,
  зарезервированные id, повторы, ссылки, лимиты, store (ошибка не ломает валидную версию, save).
- `tests/test_chat_context.py` — блоки, порядок, обрезка, история/`/clear`, бюджет, `history: false`,
  разбор команд.
- `tests/test_chat_db.py` — миграция, создание чата/сообщений, путь, соседи, активация поддерева,
  `/clear`, удаление, `stop_stale`.
- `tests/test_chat_api.py` — конфиг и сохранение, поток с подменённым транспортом (мультисообщение
  в теле), ошибки, ветки, сохранение черновика, фича-команды с заглушками.
- `tests/test_cover_letter_draft_db.py` — upsert/delete/пустой текст, удаление при отклике.

Живая проверка — стенд на копии dev-БД.

## 10. Риски

- Поток с сохранением в `finally`: отмена должна оставить `stopped`, а не потерять текст — как 015.
- Ветки: лист всегда должен быть настоящим листом; переключение поддерева — самый поздний лист.
- Длинный контекст: бюджеты в символах, без локального подсчёта токенов.
- `chat.yaml` правит пользователь: ошибки не должны ломать чат (последняя валидная версия).
- Секреты и контакты: ключ не попадает в поля сообщений, резюме — без контактов.
- Feature-команды опираются на сервисы 015/026/037; их сигнатуры расширяются необязательными
  блоками, поведение без блока не меняется.

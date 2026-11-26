# 050 — План реализации

- **Спека:** [spec.md](spec.md) (Draft 2026-11-26)
- **Issue:** [#138](https://github.com/geflex/vacancy-aggregator/issues/138) (B96)
- **Ветка/worktree:** `138-prompt-library`

## 1. Обзор

Работа делится на пять слоёв:

1. **Библиотека:** новый пакет `vacancy_aggregator.prompts` — модели, файл
   `config/prompts.yaml`, каталог встроенных промптов, сборка «встроенные + свои», проверки.
2. **Конфиги:** `llm.yaml` и `chat.yaml` хранят только ссылки; inline-промпты — ошибка;
   перекрёстные ссылки проверяются против библиотеки.
3. **Выполнение:** все места, где брался `system_prompt`/`prompts.<шаг>`, берут текст по ссылке;
   в `llm_generations` добавляется `prompt_id`.
4. **API и UI:** `/api/prompts`, новая вкладка «Настройки → Промпты», поля-списки вместо
   текстовых редакторов промптов.
5. **Миграция:** `va prompts migrate` и исправление базовой инструкции чата (#197).

Новых зависимостей нет. БД меняется одной nullable-колонкой.

## 2. Пакет `prompts` и встроенные тексты

### 2.1 Слои

Пакет `vacancy_aggregator.prompts` — низкий слой: он импортирует только `config` и стандартную
библиотеку. В `[tool.importlinter]` добавить его в слой `skills | db` (над `config`, ниже `llm`,
`chat`, `analyst`, `interview`, `tailor`, `metadata`). Фичи и API импортируют `prompts`, обратной
зависимости нет.

```
src/vacancy_aggregator/prompts/
  __init__.py        # публичные имена
  model.py           # Prompt, BuiltinPrompt, parse/validate, RequiresError
  builtin.py         # каталог builtin.*: id, имя, шаг, requires, текст
  library.py         # Library: встроенные + свои, text(), usage checks, resolve_step()
  store.py           # PromptStore: mtime, последняя валидная версия, save, version
  builtin_texts/     # тексты встроенных промптов
    chat.txt
    cover-letter.txt
    analyst.generate_sql.txt
    analyst.answer.txt
    interview.ask.txt
    interview.grade.txt
    interview.dont_know.txt
    tailor.suggest.txt
    metadata.fill.txt
```

### 2.2 Модели

`model.py`:

- `Prompt`: `id`, `name`, `text`, `requires: list[str]`; валидатор id (тот же шаблон, что в
  `llm.config`), запрет `builtin.` для своих, непустой текст, `requires` без пустых строк и
  повторов.
- `check_requires(text, requires) -> list[str]` — нормализация пробелов, регистронезависимый
  поиск; возвращает отсутствующие упоминания.
- `parse_prompts(data) -> PromptConfig` — `extra="forbid"`, повтор id, ошибки в
  `PromptConfigError` (по образцу `LlmConfigError`), проверка `requires` сразу при разборе.
- `Parse` не знает про `llm.yaml`/`chat.yaml`: перекрёстные ссылки — в потребителях.

`builtin.py`:

- таблица `BUILTINS: dict[str, BuiltinPrompt]`; тексты читаются через `importlib.resources`
  (`files("vacancy_aggregator.prompts").joinpath("builtin_texts/...")`).
- `BuiltinPrompt`: `id`, `name`, `step` (`None` для `builtin.chat`/`builtin.cover-letter`),
  `requires`, `text`.
- `STEP_BUILTINS`: `feature.step` → `builtin.<feature>.<step>`; `DEFAULT_FOR_PRESET` =
  `builtin.cover-letter`; `CHAT_BASE` = `builtin.chat`.
- `STEP_MENTIONS`: требования §3.5 спеки (шаг → список вариантов «хотя бы один»).
- Каталог — единственный источник встроенных текстов. Старые модули
  (`analyst/graph.py`, `interview/prompts/__init__.py`, `tailor/prompts/__init__.py`,
  `metadata/prompts/__init__.py`, `llm/prompt.py`, `chat/context.py`) получают значения из
  каталога, чтобы не ломать импорты тестов и фич.

### 2.3 Библиотека

`library.py`:

- `Library(custom: list[Prompt])`:
  - `prompts()` — встроенные в порядке каталога, затем свои в порядке файла;
  - `get(id) -> Prompt | BuiltinPrompt | None`;
  - `text(ref, fallback_builtin) -> str` — нет ссылки/`None` → текст fallback; иначе текст
    найденной записи; неизвестный id → `PromptMissing`;
  - `resolve_step(preset_prompts, step) -> str` — ссылка шага или встроенный шаг;
  - `used_mentions(id)` / `check_prompt(id)` — `requires` + требования шагов, где промпт выбран
    (передаются списком мест использования).
- `get_library()` — поверх `get_prompt_store().load()`; store кэширует по mtime.

`store.py` — копия `ChatConfigStore`/`LlmStore`:

- `PromptStore(path)` с `load()`, `errors`, `version()`, `check_version()`, `save(data)`,
  `save_raw(text)`;
- путь — `get_env().prompts_path`.

### 2.4 Тексты

- Перенести файлы:
  `chat/default_prompt.txt` → `prompts/builtin_texts/chat.txt` (заодно исправить #197: оставить только
  текст инструкции, без `ROLE =`/`"""`);
  `llm/default_prompt.txt` → `cover-letter.txt`;
  `analyst/prompts/*.txt`, `interview/prompts/*.txt`, `tailor/prompts/suggest.txt`,
  `metadata/prompts/fill.txt` — с именами `<feature>.<step>.txt`.
- В старых модулях оставить `DEFAULT_PROMPTS`/`BASE_PROMPT`/`DEFAULT_SYSTEM_PROMPT` как
  ссылки на каталог.
- Тест #197: в `builtin.chat` нет `ROLE =`, `"""`, `LIMITS =`; `system_prompt` сообщения чата —
  обычный текст.

## 3. Конфиги

### 3.1 `config/env.py`

- `prompts_path_override = VA_PROMPTS_PATH`, свойство `prompts_path` — рядом с `llm.yaml`.

### 3.2 `llm/config.py`

- `Preset.system_prompt` → `prompt: str | None = None`; `_check_id` для значения, если задано.
- `StepPreset.prompts: dict[str, str]` — значения проверяются как id (без пробелов/переводов
  строк); пустая строка — ошибка.
- `parse_config` по-прежнему проверяет форму файла; ссылки проверяет `llm/store.py` (там есть
  библиотека) через `validate_refs(config, library)`:
  - каждый `preset.prompt` и `prompts.<шаг>` существует в библиотеке;
  - для шаговых ссылок выполняются `STEP_MENTIONS` и `requires` промпта;
  - старый ключ `system_prompt` отсекается `extra="forbid"` с сообщением «промпт задаётся
    ссылкой `prompt`» (перехватить `ValidationError` и заменить текст, чтобы было понятно).
- `config_data`/`preset_data`/`step_preset_data`: писать `prompt` и `prompts` только если заданы.
- `upsert_preset` валидирует ссылки перед записью.

### 3.3 `chat/config.py` и `chat/store.py`

- Удалить `ChatPrompt` и `prompts` из `ChatConfig`; `parse_chat_config` не ждёт раздела и
  сообщает «раздел prompts переехал в prompts.yaml», если он есть.
- `ChatConfigOut/Write` без `prompts`; `command_data`/`config_data` без `prompts`.
- `ChatConfigStore` проверяет ссылки команд по библиотеке (`kind=prompt` → `prompt` существует);
  иначе — ошибка файла и последняя валидная версия.
- `_config_out` отдаёт `default_prompt` из `builtin.chat`.

### 3.4 Кросс-проверки

- `api/routes/prompts.py` при сохранении библиотеки:
  - строит `Library` из присланных своих промптов;
  - читает текущие `llm_store.load()` и `chat_store.load()`;
  - запрещает удалять используемый id (собирает `used_in`);
  - для каждого места использования проверяет `requires` и `STEP_MENTIONS`; ошибки — 422.
- `api/routes/llm.py` при сохранении и `upsert_preset`, `api/routes/chat.py` при сохранении
  проверяют ссылки; ошибки — 422 в общем формате.
- При ручной правке файла та же проверка выполняется в `store.load()`; файл с ошибкой не
  применяется.

## 4. Выполнение

- `llm/routes/llm.py::generation_stream`: `system = library.text(preset.prompt,
  DEFAULT_FOR_PRESET)`; в `llm_generations` писать `prompt_id=preset.prompt` и снимок `system`.
- `chat/service.py`: для `/cl-write` — то же; `prompt_id` в генерацию; `system_prompt` в
  сообщение — как сейчас.
- `analyst/service.py`, `interview/service.py`, `tailor/service.py`, `metadata/service.py`:
  `Prepared.prompts()` → `library.resolve_step(self.preset.prompts, step)`; ошибка неизвестного
  промпта превращается в `*Unavailable` с понятным текстом.
- `analyst/graph.py`, `interview/graph.py` и остальные места, где читается `DEFAULT_PROMPTS`,
  получают встроенный текст из каталога (поведение не меняется).
- Блоки контекста, сборка user-сообщения и лимиты не меняются.

## 5. БД

- `db/models.py`, `LlmGeneration`: `prompt_id: Mapped[str | None]` — `Text`, nullable, без FK.
- Миграция `va db revision -m "llm generation prompt id"` (добавить колонку, downgrade — drop).
- Backfill не нужен: старые записи `NULL`.
- `domain/generations.py` (или где создаётся запись) — сохранять `prompt_id`.
- Проверка миграции — на стенде/копии dev-БД, не на рабочем контейнере.

## 6. API и схемы

- `api/schemas/prompts.py`: `PromptIO` (id/name/text/requires), `PromptOut` (+`builtin`,
  `used_in`), `PromptConfigOut` (prompts/errors/version), `PromptConfigWrite`
  (prompts/version).
- `api/routes/prompts.py`: GET/PUT; собирает `used_in` из `llm_store` и `chat_store`.
- `api/deps.py`: `PromptStoreDep`; `api/app.py`: роутер.
- `api/schemas/llm.py`: `LlmPresetIO.prompt`, `AnalystPresetIO.prompts: dict[str, str]` (id);
  удалить `default_system_prompt`/`default_*_prompts`; `GenerationOut/Detail.prompt_id`.
- `api/schemas/chat.py`: убрать `prompts`; `ChatConfigWrite` без поля.
- `api/routes/llm.py`: `_config_out` без встроенных промптов; `_effective_preset` — `prompt`
  в `allowed` вместо `system_prompt`; проверка ссылки в `overrides`.
- `api/routes/chat.py`, `api/routes/settings.py`: обновить вызовы, если используются поля.

## 7. Frontend

- `api/types/prompts.ts`: `Prompt`, `PromptOut`, `PromptConfig`, `PromptConfigWrite`.
- `api/prompts.ts`: `usePrompts`, `useSavePrompts`, ключ `['prompts']`.
- `components/prompts/PromptsTab.tsx`: таблица, модалка, копия встроенного, удаление с проверкой,
  `useDiscardGuard`, ошибки `prompts.yaml`.
- `SettingsPage.tsx`: вкладка `prompts`, маршрут `/settings/prompts`, dirty-state.
- `components/llm/PresetFields.tsx`: поле со списком промптов вместо `Textarea`; подсказка —
  встроенный текст; кнопка «Скопировать в библиотеку» (ведёт на новую вкладку/открывает
  модалку с копией).
- `components/llm/StepPresets.tsx`: для каждого шага — `Select` промптов (пусто — встроенный);
  сводка — «встроенный»/название; убрать `builtins`-подсказку из `StepPresetKind` или заменить
  на список из `/prompts`.
- `components/llm/LlmTab.tsx`: колонка «Промпт» показывает выбранный промпт/«встроенный»;
  ссылка на вкладку.
- `components/chat/ChatTab.tsx`: убрать карточку библиотеки, брать промпты из `usePrompts`;
  ссылка на «Промпты».
- `components/llm/CoverLetterGenerator.tsx`, `lib/llm.ts`, `api/llm.ts`: `PresetDraft.prompt`,
  `overrides` с `prompt`, «загрузить из истории» по `prompt_id`.
- `api/types/llm.ts`: `LlmPreset.prompt`, `Generation.prompt_id`, удалить `default_*prompts`.
- `api/types/chat.ts`: убрать `prompts`, `ChatPrompt`.
- Везде — `QueryStatus` при `data === undefined`, `size="xs"`, горизонтальная прокрутка таблиц.

## 8. Миграция

- `prompts/migrate.py`: чистая функция `plan_migration(llm_doc, chat_doc, existing)` →
  новые документы + записи библиотеки; `apply_migration(paths, dry_run)` с `*.bak-<timestamp>`.
- `cli.py`: `prompts_app` + команда `prompts migrate [--dry-run]`; пути из `get_env()`, вывод
  плана и предупреждений.
- Правила id: `preset.<preset-id>` для общего пресета, `<preset-id>.<шаг>` для шага, id из
  `chat.yaml` как есть; конфликт с другим текстом — ошибка (для chat — префикс `chat.`).
- Сохранять комментарии через `ruamel`; пустой `prompts.yaml` — с заголовком-комментарием.
- Тесты: сухой прогон, перенос обоих файлов, повторный запуск, конфликт id, комментарии.

## 9. Тесты

- `tests/test_prompts_config.py`: разбор, id, `requires`, дубли, `builtin.`-префикс, каталог,
  `text`/`resolve_step`, `STEP_MENTIONS`.
- `tests/test_llm_config.py`: `prompt` вместо текста, inline-ошибки, неизвестная ссылка,
  требования шагов, сериализация.
- `tests/test_chat_config.py`: нет `prompts`, ссылки команд, старое поле.
- `tests/test_prompts_api.py` (или в `test_llm_db.py`): GET/PUT, встроенные read-only,
  удаление используемого, stale version, 422 на `requires` и шаговые требования.
- `tests/test_llm_db.py` / `test_analyst_api.py` / `test_interview_api.py`: обновить ожидания
  (`prompt_id`, отсутствие `default_*_prompts`).
- `tests/test_chat_api.py`: команды ссылаются на `/api/prompts`, библиотека не в чате.
- `tests/test_prompts_migrate.py`: миграция на временных файлах.
- Тесты не читают `config/*.yaml` (кроме «разбирается без ошибок»).

## 10. Порядок работ

1. Пакет `prompts`, перенос встроенных текстов, тесты каталога/разбора.
2. `env`, `llm/config`, `chat/config`, stores и их тесты.
3. Выполнение (llm/chat/шаги) и тесты разрешения.
4. БД `prompt_id` + миграция + тесты.
5. API `/api/prompts`, схемы, `llm`/`chat` API, тесты.
6. Frontend: типы, API, вкладка, редакторы, диалог.
7. `va prompts migrate`, поставка `config/prompts.yaml`, `config/chat.yaml`, #197.
8. README, спеки 015/025/026/037/045/047, прогон `ruff`/`mypy`/`pytest`/`tsc`/`oxlint`.

## 11. Риски и решения

- **Циклы импортов** между фичами и библиотекой: встроенные тексты вынесены в низкий пакет
  `prompts`; фичи импортируют его, обратной зависимости нет.
- **Сломается рабочая настройка пользователя** (inline-промпты в его `llm.yaml`): ошибка
  разбора + `va prompts migrate`; на рабочем контейнере миграцию запускать осознанно, перед
  этим — бэкап `llm.yaml`/`chat.yaml` (команда сама делает `.bak`).
- **Две проверки одних и тех же данных** (разбор/store/API): держать правила в `prompts`
  (`check_requires`, `STEP_MENTIONS`) и вызывать из всех трёх мест, не дублировать тексты ошибок.
- **Удаление промпта во время работы**: API проверяет использования по текущим конфигам;
  ручная правка ловится при загрузке, фича становится недоступной, данные не меняются.
- **Переезд файлов промптов** меняет пути в тестах/пакетах: старые константы остаются
  обёртками, новые тесты используют каталог.
- **`prompt_id` в истории**: nullable и без FK, удаление промпта историю не ломает;
  `system_prompt` остаётся источником истины для воспроизведения.

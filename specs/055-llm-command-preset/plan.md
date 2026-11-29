# План 055 — команда как пресет, единый `llm.yaml`

## 1. Порядок работ

1. **Конфиг и миграция** — новая модель `llm/config.py`, удаление `chat/config.py`,
   `va llm migrate`, тесты разбора/слияния/конверсии.
2. **Разрешение запроса** — функции «провайдер → команда → шаг», модель/параметры/промпт,
   проверки и предупреждения; тесты.
3. **Backend-фичи** — 015, 025, 026, 037, 045, 047, 052 и 050 переводятся на команды;
   миграция БД (`command_id`, `chat_threads.provider_id/model`), API и схемы.
4. **Frontend API/типы** — новые типы `LlmConfig`, `Command`, `Provider.models`,
   `Prompt.for`; удаление типов пресетов, обновление запросов.
5. **Настройки → LLM** — единая вкладка: команды, умолчания, лимиты, провайдеры внизу;
   редактор команды со шагами; удаление вкладки «Чат».
6. **Страницы фич и чат** — выбор команды (отклик, аналитик, подготовка, адаптация,
   дозаполнение), выбор провайдера/модели в чате, детали сообщения.
7. **Промпты** — `for`, фильтрация, «где используется» для разбора ленты.
8. **Конфиги и документация** — новый `config/llm.yaml`, удаление `config/chat.yaml`,
   README, спеки 015/025/026/037/045/047/050/052, реестр.
9. **Проверки и PR** — ruff, mypy, pytest, tsc/oxlint, живой прогон на стенде, PR.

## 2. Модули

### 2.1 `src/vacancy_aggregator/llm/config.py`

- `Provider.params`, `Provider.models: list[Model]`.
- `Command` вместо `Preset`/`StepPreset`: `kind`, `provider`, `model`, `params`, `prompt`,
  `context`, `history`, `lang`, `steps`, `review`, `enabled`, `in_chat`.
- `Step`: `prompt`, `model`, `params`.
- `Defaults`, `LlmConfig` (providers, commands, defaults, limits).
- `STEPS_BY_KIND`, `effective_params`, `resolve_model`, `command_prompt(command, step)`.
- `parse_config` → `(config, warnings)` или `LlmConfigError`; `prompt_uses`.
- `merge_params(base, override)` с удалением по `null`.

### 2.2 `src/vacancy_aggregator/llm/store.py`

- Новый `config_data` (providers/commands/defaults/limits).
- `save` целого документа; upsert команды для диалогов не нужен (удаляется).
- Ошибка устаревшего формата с подсказкой `va llm migrate`.
- `va llm migrate` в `llm/migrate.py`: чтение старого `llm.yaml` + `chat.yaml`, конверсия,
  запись, `.bak`, `--dry-run`.

### 2.3 `chat/config.py`

- Удаляется; `ChatCommand`/`ChatLimits`/`review_settings` переезжают в `llm/config.py`.
- `ChatConfigStore`/`get_chat_store` удаляются; `ChatStoreDep` убирается из API; страница чата
  получает команды из `GET /api/llm` (или тонкий `GET /api/chat`).

### 2.4 Backend-фичи

- **015 `api/routes/llm.py`:** `_effective_command` вместо `_effective_preset`, `command_id`,
  генерации пишут `command_id`.
- **025 `analyst/service.py`, routes:** `command_id`, шаги с моделью/параметрами.
- **026 `interview/service.py`, routes:** `command_id`; шаги ask/grade/dont_know.
- **037 `tailor/service.py`, routes:** `command_id`; шаг suggest.
- **047 `metadata/service.py`, routes:** `command_id` из `defaults.metadata`.
- **045 `chat/service.py`, routes:** `Ready` → `Resolved` (provider/model/params/command);
  свободный чат на `thread.provider_id/model`; prompt-команда наследует выбор чата.
- **052 `feed_review/service.py`:** `steps` вместо `prompts`, параметры шагов.
- **050 `api/routes/prompts.py`:** `for`, единый `prompt_uses`, feed-review в «где используется».

### 2.5 БД

Одна миграция:
- `chat_threads`: `provider_id text null`, `model text null`;
- `llm_generations`, `cv_adaptations`, `analyst_runs`, `interview_sessions`: `command_id text null`.
- Индексы не нужны (поиск по id нет).
- Alembic autogenerate + вычитка; проверка на стенде.

### 2.6 Frontend

- `api/types`: `LlmProvider.params/models`, `LlmCommand`, `LlmStep`, `LlmDefaults`,
  `LlmLimits`, `ChatCommand = LlmCommand`; удаление `LlmPreset`, `AnalystPreset` и т.п.
- `api/llm.ts`: `GET/PUT /llm`, убрать preset endpoints.
- `components/llm/LlmTab.tsx`: команды + умолчания + лимиты + провайдеры внизу.
- `CommandEditor.tsx` (новый): общий редактор со шагами; удалить `StepPresets.tsx`,
  `AnalystPresets.tsx`, `PresetFields.tsx` (или переписать).
- `ChatTab.tsx` и `/settings/chat` удалить.
- `components/chat/Composer.tsx`: провайдер/модель вместо пресета.
- `CoverLetterGenerator.tsx`, `AnalystPage`, `StartSessionModal`, `TailorPage`,
  `MetadataFill` — выбор команды.
- `lib/llm.ts`: `commandTitle`, `paramsLine`, эффективные параметры.
- `ChatMessageView` — детали: команда, шаги, параметры.

## 3. Риски

- **Объём:** затронуты почти все LLM-фичи. Снижение — единая функция разрешения запроса и
  общий редактор команды; фичи не дублируют логику.
- **Старые конфиги:** конверсия в памяти не делается; ошибка + `va llm migrate` — предсказуемо.
  Старые записи БД сохраняются через `preset_id`.
- **Незавершённые сессии 026:** после миграции без `command_id` не продолжаются; сообщение в UI.
- **Модель ответа и structured output:** шаги сохраняют свои проверки; смена модели на шаге не
  отключает проверку инструментов.
- **Кэш:** только документация и отображение эффективных параметров; поведение провайдера не
  обещаем.

## 4. Проверка

- `uv run ruff check .`, `uv run ruff format .`, `uv run mypy`, `uv run lint-imports`,
  `uv run pytest`.
- `cd frontend && npx tsc -b && npx oxlint`.
- `va llm migrate --dry-run` на копии текущих `config/llm.yaml` + `config/chat.yaml`, затем
  миграция на копии и запуск стенда (`scripts/stand.py`) для живых проверок: настройки, чат,
  отклик, аналитик, подготовка, адаптация, метаданные, разбор ленты.
- Проверить «где используется» у `builtin.feed-review.*`.

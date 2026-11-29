# Задачи 055

## Конфиг и миграция

- [x] `llm/config.py`: `Provider.params/models`, `Command`, `Step`, `Defaults`, `LlmConfig`,
      `STEPS_BY_KIND`, `effective_params`, `resolve_model`, `prompt_uses`; предупреждения.
- [x] Удалить `chat/config.py`; перенести `review_settings`, `RESERVED_IDS` и лимиты.
- [x] `llm/store.py`: новый `config_data`, сохранение единого файла, ошибка устаревшего формата.
- [x] `llm/migrate.py` + `va llm migrate [--dry-run]`: конверсия `presets`, `*_presets`, `chat.yaml`; `.bak`.
- [x] `config/llm.yaml` в новом формате; удалить `config/chat.yaml`; обновить `config/env.py`
      (убрать `chat_path`/`VA_CHAT_PATH`).
- [x] Тесты: разбор, предупреждения, слияние параметров (включая `null` и `max_tokens`), миграция
      старого набора, запрет reserved-ключей, привязка `for`.

## Backend

- [x] `Ready`/`Resolved`: выбор команды, модели шага, эффективных параметров; тесты.
- [x] 015: генерация письма по `command_id`, `overrides`, `llm_generations.command_id`.
- [x] 025: аналитик по `command_id`, модель/параметры шагов, `analyst_runs.command_id`.
- [x] 026: сессия по `command_id`, шаги, `interview_sessions.command_id`.
- [x] 037: адаптация по `command_id`, шаг suggest, `cv_adaptations.command_id`.
- [x] 047: метаданные по `defaults.metadata`, `command_id`.
- [x] 045: чат на `thread.provider_id/model`, prompt-команда наследует выбор; `chat_threads`.
- [x] 052: `steps` и параметры шагов разбора ленты.
- [x] 050: `Prompt.for`, фильтрация, использования (`feed_review` исправлен).
- [x] `api/schemas` и routes: новые типы, удаление preset-эндпоинтов, `GET /api/chat` как
      представление единого конфига.
- [x] Alembic-миграция: `command_id` в четырёх таблицах, `chat_threads.provider_id/model`.

## Frontend

- [x] `api/types`, `api/llm`, `api/chat`, `api/analyst`, `api/interview`, `api/llmContext`:
      команды, модели провайдера, `provider_id/model`, `command_id`.
- [x] `LlmTab`: команды, умолчания, лимиты, провайдеры внизу; предупреждения.
- [x] `CommandEditor`: общие поля, параметры с наследованием, шаги (промпт/модель/параметры),
      контекст/язык/review; защита черновика.
- [x] Удалить `ChatTab`, `/settings/chat`, preset-редакторы (`StepPresets`, `AnalystPresets`,
      `PresetFields`) или переписать под команды.
- [x] Чат: провайдер/модель у поля ввода, команда важнее, детали сообщения.
- [x] Отклик, аналитик, подготовка, адаптация, метаданные: выбор команды вместо пресета.
- [x] Промпты: `for` в редакторе, фильтрация в команде, «где используется» для ленты.

## Документация

- [x] Правки 015, 025, 026, 037, 045, 047, 050, 052 (разделы из спеки 055 §11) с историей.
- [x] `specs/README.md`: строка 055.
- [x] `README.md`: настройки LLM, один файл, миграция.
- [x] Комментарии в `config/llm.yaml` и `config/prompts.yaml`.

## Проверки

- [x] `uv run ruff check .`, `uv run ruff format .`, `uv run mypy`, `uv run lint-imports`,
      `uv run pytest`.
- [x] `cd frontend && npx tsc -b && npx oxlint`.
- [x] Стенд на копии dev-БД: настройки, чат, отклик, аналитик, подготовка, адаптация, метаданные,
      разбор ленты; `stand.py cleanup`.
- [x] PR в `main`, `Closes #199`, комментарий в issue.

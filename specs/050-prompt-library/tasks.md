# 050 — Задачи

- **Спека:** [spec.md](spec.md) · **План:** [plan.md](plan.md)
- Отмечать выполненные пункты `[x]`; незапланированное — в issue, не в задачи.

## 1. Пакет библиотеки

- [x] 1.1 `config/env.py`: `VA_PROMPTS_PATH`, свойство `prompts_path` рядом с `llm.yaml`.
- [x] 1.2 `prompts/model.py`: `Prompt`, `PromptConfig`, `parse_prompts`, `PromptConfigError`,
      проверка id (в т.ч. запрет `builtin.`), текста и `requires`.
- [x] 1.3 `prompts/builtin_texts/` и `prompts/builtin.py`: перенести тексты (chat, cover-letter,
      analyst.generate_sql/answer, interview.ask/grade/dont_know, tailor.suggest, metadata.fill),
      каталог с id/именем/шагом/`requires`; `STEP_MENTIONS` из спеки §3.5.
- [x] 1.4 Старые константы (`chat.context.BASE_PROMPT`, `llm.prompt.DEFAULT_SYSTEM_PROMPT`,
      `DEFAULT_PROMPTS` шаговых пакетов) — обёртки над каталогом; тесты не ломаются.
- [x] 1.5 `prompts/library.py`: `Library` (встроенные + свои), `get`, `text`, `resolve_step`,
      `used_mentions`, `check_prompt`; `get_library()`.
- [x] 1.6 `prompts/store.py`: `PromptStore` по образцу `LlmStore` (mtime, последняя валидная
      версия, `version`, `save`, `save_raw`); `get_prompt_store()`.
- [x] 1.7 Тесты `tests/test_prompts_config.py`: разбор, id, `requires`, дубли, `builtin.`,
      каталог, `text`/`resolve_step`, `STEP_MENTIONS`.
- [x] 1.8 Тест #197: в `builtin.chat` нет `ROLE =`, `"""`, другого Python-кода.

## 2. Конфиги LLM и чата

- [x] 2.1 `llm/config.py`: `Preset.prompt` вместо `system_prompt`, id-валидация; `StepPreset.prompts`
      — id, пустые строки и текст с пробелами — ошибка.
- [x] 2.2 `llm/store.py`: `validate_refs` по библиотеке (существование, `requires`,
      `STEP_MENTIONS`); вызов при загрузке, сохранении и `upsert_preset`; понятное сообщение для
      старого `system_prompt`.
- [x] 2.3 `llm/store.py`: `preset_data`/`step_preset_data`/`config_data` пишут `prompt`/`prompts`.
- [x] 2.4 `chat/config.py`: удалить `ChatPrompt` и `prompts`; ошибка на старый раздел.
- [x] 2.5 `chat/store.py`: проверка ссылок команд по библиотеке; `config_data` без `prompts`.
- [x] 2.6 Обновить `tests/test_llm.py`, `tests/test_chat_config.py`, `tests/test_chat_context.py`
      под новый формат; добавить ошибки inline-промптов и неизвестных ссылок.

## 3. Выполнение

- [x] 3.1 `llm/prompt.py`/`api/routes/llm.py`: системный промпт генерации из библиотеки,
      `overrides.prompt` вместо `system_prompt`.
- [x] 3.2 `chat/service.py`: `/cl-write` и фича-команды берут промпт из библиотеки; снимок
      `system_prompt` не меняется.
- [x] 3.3 `analyst/service.py`, `interview/service.py`, `tailor/service.py`,
      `metadata/service.py`: `Prepared.prompts()` через `Library.resolve_step`; неизвестный
      промпт — `*Unavailable` с понятным текстом.
- [x] 3.4 Тесты разрешения: встроенный по умолчанию, явный `builtin.*`, свой промпт, удалённый
      промпт.

## 4. БД и происхождение

- [x] 4.1 `db/models.py`: `LlmGeneration.prompt_id` (nullable, без FK).
- [x] 4.2 Миграция `va db revision`; вычитать, downgrade; проверить на копии dev-БД.
- [x] 4.3 Сохранять `prompt_id` при генерации письма (диалог, чат); отдавать в
      `GenerationOut`/`GenerationDetail`.
- [x] 4.4 Тест: генерация пишет `prompt_id`, старые записи `NULL`, история открывается.

## 5. API

- [x] 5.1 `api/schemas/prompts.py` и экспорт в `api/schemas/__init__.py`.
- [x] 5.2 `api/routes/prompts.py`: GET/PUT, `used_in`, read-only `builtin.*`, удаление
      используемого, проверка `requires`/`STEP_MENTIONS`, stale version.
- [x] 5.3 `api/deps.py`, `api/app.py`: `PromptStoreDep`, роутер.
- [x] 5.4 `api/schemas/llm.py`: `prompt`, `prompts` из id, `prompt_id` в генерации; убрать
      `default_*prompts`.
- [x] 5.5 `api/routes/llm.py`: `_config_out`, `_effective_preset`, сохранение с проверкой ссылок.
- [x] 5.6 `api/schemas/chat.py`, `api/routes/chat.py`: без `prompts`; проверка ссылок команд.
- [x] 5.7 `api/routes/settings.py`: обновить использование встроенных промптов/поля, если есть.
- [x] 5.8 Тесты API: библиотека, read-only, удаление, 422, `llm`/`chat` со ссылками.

## 6. Frontend

- [x] 6.1 `api/types/prompts.ts`, `api/prompts.ts` (`usePrompts`, `useSavePrompts`).
- [x] 6.2 `components/prompts/PromptsTab.tsx`: таблица (название/id, тип, использования),
      модалка (id/название/текст/`requires`), копия встроенного, удаление с подсказкой,
      `useDiscardGuard`, ошибки файла.
- [x] 6.3 `SettingsPage.tsx`: вкладка и маршрут `/settings/prompts`, dirty-state.
- [x] 6.4 `api/types/llm.ts`, `api/types/chat.ts`, `lib/llm.ts`: `prompt`, `prompt_id`, убрать
      `default_*prompts`, `ChatPrompt`.
- [x] 6.5 `components/llm/PresetFields.tsx`: `Select` промптов вместо `Textarea`; копирование
      встроенного.
- [x] 6.6 `components/llm/StepPresets.tsx`: на каждый шаг — `Select` из библиотеки; сводка и
      подсказки.
- [x] 6.7 `components/llm/LlmTab.tsx`: колонка «Промпт», ссылка на вкладку.
- [x] 6.8 `components/chat/ChatTab.tsx`: без карточки библиотеки, промпты из `usePrompts`,
      ссылка на вкладку.
- [x] 6.9 `components/llm/CoverLetterGenerator.tsx`: `prompt` в `overrides`, «загрузить из
      истории» по `prompt_id`.
- [x] 6.10 `npx tsc -b && npx oxlint`; проверить `QueryStatus`, `size="xs"`, прокрутку таблиц.

## 7. Миграция и поставка

- [x] 7.1 `prompts/migrate.py`: план переноса, id-правила, `*.bak`, dry-run, идемпотентность.
- [x] 7.2 `cli.py`: `va prompts migrate [--dry-run]`.
- [x] 7.3 Тесты `tests/test_prompts_migrate.py`: оба конфига, повтор, конфликт, комментарии.
- [x] 7.4 `config/prompts.yaml`: перенести промпты из `config/chat.yaml` (в поставке —
      `cv-eval`, `cl-eval`; добавленные пользователем переносит `va prompts migrate`);
      `config/chat.yaml` — только команды/лимиты/пресет.
- [x] 7.5 Проверить `config/llm.yaml` поставки: inline-промптов нет, формат не ломается.

## 8. Документация и проверки

- [x] 8.1 Правки спек 015, 025, 026, 037, 045, 047 (§9 спеки) с записями в «Историю
      изменений».
- [x] 8.2 `README.md`: вкладка «Промпты», `VA_PROMPTS_PATH`, `va prompts migrate`, связь
      промптов и пресетов.
- [x] 8.3 `uv run ruff check .`, `uv run ruff format .`, `uv run mypy`, `uv run lint-imports`,
      `uv run pytest`; `npx tsc -b && npx oxlint`.
- [x] 8.4 Живая проверка на стенде копии dev-БД: миграция, `/api/prompts`, вкладка; генерация
      с двумя пресетами на одном промпте проверена тестами (на стенде не было ключей), `cleanup`.

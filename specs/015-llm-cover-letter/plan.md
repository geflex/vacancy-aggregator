# 015 — План: генерация сопроводительного письма LLM

Спека: [spec.md](spec.md).

## 1. Модули backend

Новый пакет `src/vacancy_aggregator/llm/`:

| Модуль | Что |
|--------|-----|
| `config.py` | Pydantic-модели `Provider`, `Preset`, `LlmConfig`; `parse_config(data)` → `LlmConfig` или `LlmConfigError(errors)`. Проверки: уникальные `id`, `preset.provider` существует, `default_preset` существует, `base_url` обязателен для `openai`, запрещённые ключи в `params` (`model`, `messages`, `system`, `stream`). Известные параметры протоколов (подсказки UI). |
| `store.py` | `LlmStore` — `config/llm.yaml` (по образцу `RegistryStore` из `skills/store.py`): перечитывание по mtime, последний валидный конфиг при ошибке, версия (sha), правки через round-trip документ (`merge_into`, `write_atomic`): `save(data)` — весь документ, `upsert_preset(preset)`. |
| `secrets.py` | `SecretStore` — `VA_DATA_DIR/secrets.yaml` (`api_keys: {provider_id: key}`), права `0600`, атомарная запись. `resolve(provider)` → `(key, source)`: файл, затем `os.environ[provider.api_key_env]`. `status()` → `{set, last4, source}`. |
| `prompt.py` | Чистые функции: `DEFAULT_SYSTEM_PROMPT`; `vacancy_block(...)`; `resume_text(ResolvedCv)` — без контактов; `user_prompt(vacancy, resume, lang)`. |
| `resume.py` | Файл резюме для генерации: `kind(filename)` → `text | pdf | unsupported`; `text_of(bytes)` (UTF-8, с BOM); `pdf_text(bytes)` — через `pypdf`; пустой текст → ошибка «нет текстового слоя». |
| `protocols.py` | Чистые: `build_request(provider, model, params, system, user, pdf)` → `(url, headers, json)` для `anthropic` (Messages API, `document`-блок для PDF, `max_tokens` по умолчанию 1024) и `openai` (Chat Completions, `file`-часть для PDF, `stream_options.include_usage` если не задан в `params`). Разбор SSE: `parse_event(protocol, data)` → `Delta(text) | Usage(in, out) | Failure(message) | None`. |
| `client.py` | `stream(http: httpx.AsyncClient, request)` → async-итератор событий; не-2xx → `Failure` с текстом ошибки из тела ответа. |

Без SDK провайдеров: оба протокола — `httpx` (уже в зависимостях), тесты — `httpx.MockTransport`.
Новая зависимость — только `pypdf`.

`config/env.py`: `llm_path_override` (`VA_LLM_PATH`), свойство `llm_path` (рядом с `settings.yaml`).

## 2. База

Миграция `0015_llm_generations`, таблица `llm_generations` (§5.1 спеки):

```
id bigserial PK, created_at timestamptz default now(),
vacancy_id → vacancies ON DELETE SET NULL, cv_variant_id → cv_variants ON DELETE SET NULL,
resume_filename text, resume_sha256 text, resume_mode text  -- variant | text | pdf
preset_id text, provider_id text, protocol text, model text, params jsonb,
system_prompt text, user_prompt text, lang text,
output text default '', status text  -- running | done | stopped | error
error text, input_tokens int, output_tokens int, duration_ms int,
rating smallint check 1..5, note text default '', applied bool default false
index (vacancy_id, created_at desc), index (created_at desc)
```

`running` — промежуточный статус на время потока; при старте приложения «зависшие» `running`
старше 10 минут → `stopped` (на случай падения процесса).

Домен `domain/generations.py`: `start(...)`, `finish(id, output, status, error, usage, duration)`,
`list_(filters)`, `get`, `rate(id, rating, note)`, `delete(ids)`, `summary()` (group by
`preset_id, provider_id, model`), `mark_applied(id, vacancy_id)`.

## 3. API — `api/routes/llm.py`

Эндпоинты из §7 спеки. Особенности:

- `POST /api/vacancies/{id}/cover-letter` — multipart. В сессии запроса: вакансия, вариант
  (`cv_domain.resolve_variant`, ошибки варианта → 422), конфиг, ключ (нет → 409), сборка
  промптов и тела запроса. Затем `StreamingResponse` (`application/x-ndjson`): генератор
  создаёт запись `running` в своей транзакции (фабрика сессий — зависимость
  `get_session_factory`, в тестах подменяется), отдаёт `{generation_id}`, затем `{delta}`,
  в конце `{done, usage}` или `{error}` и записывает итог. Отключение клиента
  (`CancelledError`/`GeneratorExit`) → `stopped` с полученным текстом; запись итога — в
  `asyncio.shield`.
- HTTP-клиент — зависимость `get_llm_http` (общий `httpx.AsyncClient`, таймаут чтения 120 с),
  тесты подменяют транспортом.
- Ключи никогда не логируются: `httpx` логирует только URL; в ошибках провайдера текст тела,
  без заголовков.
- Отклик (002): `POST …/application` — необязательное поле `generation_id` →
  `mark_applied`. `RESUME_EXTENSIONS` + `.md`.

## 4. Frontend

| Файл | Что |
|------|-----|
| `api/types.ts` | `LlmConfig`, `LlmProvider`, `LlmPreset`, `KeyStatus`, `Generation`, `GenerationSummary` |
| `lib/llm.ts` | `streamCoverLetter(vacancyId, form, onEvent, signal)` — fetch + чтение NDJSON; форматирование параметров |
| `components/llm/ParamsEditor.tsx` | ключ–значение с автодополнением известных параметров протокола; значение: число/строка/bool/JSON |
| `components/llm/PresetFields.tsx` | провайдер, модель, `pdf_input`, параметры, системный промпт (плейсхолдер — встроенный) |
| `components/llm/CoverLetterGenerator.tsx` | в `ApplyModal`: пресет, RU/EN, «Сгенерировать»/«Остановить», «Параметры» (переопределение, «Сохранить как новый» / «Обновить» / «Сбросить»), «История (N)» |
| `components/llm/LlmTab.tsx` | вкладка настроек «LLM»: провайдеры + ключи, пресеты, пресет по умолчанию, ошибки файла |
| `pages/GenerationsPage.tsx` | `/generations`: таблица с фильтрами, карточка (оценка 1–5, заметка, удаление), «Сравнить» (2–4, подсветка отличий параметров), сводка |
| `components/Application.tsx` | `ApplyModal`: генератор над полем письма, `.md` в `accept`, `generation_id` при отклике |
| `components/Layout.tsx`, `main.tsx` | пункт меню и маршрут «Генерации» |

## 5. Начальный `config/llm.yaml`

Провайдеры: anthropic, openai, xai, deepseek, qwen, moonshot, zhipu (адреса и `api_key_env` —
по документации на момент реализации). Пресеты: по одному на провайдера с флагманской или
дешёвой моделью и минимальными `params`; `default_preset` — Anthropic Sonnet.

## 6. Порядок и риски

1. Конфиг + store + секреты → промпт/протоколы/SSE (чистые, тесты) → миграция и домен истории
   → API → frontend → живая проверка одним ключом.
2. Риск: OpenAI-совместимые провайдеры по-разному отвечают на `stream_options` — если
   провайдер не поддерживает, пользователь задаёт `stream_options: null` в `params` (тогда ключ
   не отправляется). Учтено в `build_request`.
3. Риск: отмена потока в Starlette — проверить тестом, что `stopped` записывается.

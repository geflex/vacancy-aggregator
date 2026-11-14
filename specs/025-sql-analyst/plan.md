# 025 — План: аналитик

Спека: [spec.md](spec.md). Библиотеки: `langgraph` 1.2, `langchain-core` 1.7, `langchain-anthropic`,
`langchain-openai`, `sqlglot` 30 (разбор SQL).

## 1. Модули

Новый пакет `src/vacancy_aggregator/analyst/`:

| Модуль | Что делает |
|---|---|
| `validate.py` | Проверка SQL (спека §5 п. 3) на `sqlglot`, чистая функция: один запрос `SELECT`/`WITH`, без изменяющих данные узлов (в т. ч. в CTE), без `SELECT INTO`, без плейсхолдеров `$n`; таблицы — представления `analyst`, имена своих CTE или табличные функции; функции из запрещённого списка (`pg_*`, `set_config`, `dblink*`, `lo_*`, `*_to_xml`) отклоняются. Возвращает разобранное дерево для подстановки §3. |
| `sandbox.py` | Выполнение: отдельное соединение asyncpg под `va_analyst` (DSN из `DATABASE_URL` с другим пользователем и паролем `VA_ANALYST_DB_PASSWORD`), транзакция `READ ONLY` + `SET LOCAL statement_timeout` + `SET LOCAL search_path = analyst`, курсор с выборкой `row_limit + 1` строк (лишняя — признак обрезки), всегда откат. Значения → JSON (числа, строки, даты ISO, jsonb как есть). Фабрика соединений подменяется в тестах. |
| `match.py` | Виртуальные таблицы совпадения (спека §3.1): находит в дереве ссылки на `vacancy_match` / `vacancy_missing_skills` / `vacancy_short_skills`, считает оценки (`ranking_experience` по профилю + навыки позиции из `VacancyGroup.merged` + `cv.match.match`, как `_matches` ленты) и кладёт их JSON-массивами в переменные транзакции `va.match_scores`, `va.match_missing`, `va.match_short` (`set_config(…, true)` перед запросом агента). Одноимённые представления схемы `analyst` (миграция 0026) читают их через `current_setting(…, true)`; без значения — пусто. Запрос агента не перезаписывается: генерация SQL обратно из дерева sqlglot меняет запросы (`generate_series` → `EXPLODING_GENERATE_SERIES`). |
| `schema.py` | Описание схемы для модели: статичный текст `schema.md` + данные из БД через песочницу (значения перечислимых полей с числом вакансий, платформы, источники с числом вакансий, имена полей площадок по площадкам). |
| `places.py` | Виртуальная таблица `analyst.places` (спека §3.2): узлы `places.yaml` JSON-массивом `[[place, kind, country], …]` в переменную транзакции `va.places`, если запрос её читает. |
| `lookup.py` | Справочники `lookup` (спека §4.2): фиксированные запросы под ролью `va_analyst` (`run_many` без лимита строк песочницы) дают значения с числом вакансий; реестры добавляют синонимы, у мест — вид и страну. Сопоставление строки запроса — чистая функция в Python (подстрока имени или синонима, регулярки реестра — на строке запроса). |
| `tools.py` | Инструменты `run_sql`, `lookup`, `cannot_answer` (pydantic-схемы → функции в формате OpenAI) и разбор вызовов модели, включая `invalid_tool_calls` и JSON в тексте при `auto`. |
| `prompts/` | Встроенные промпты шагов: `generate_sql.txt`, `answer.txt`. |
| `models.py` | Модель LangChain по пресету аналитика: `ChatAnthropic` / `ChatOpenAI` (`base_url` провайдера), `max_retries=0` (повторы — политикой узла). Параметры пресета: известные поля модели — аргументами конструктора, остальные — в тело запроса (`model_kwargs` / `extra_body`), как «отправляются как есть» в 015. `ToolWriter` — модель шага `generate_sql`: `bind_tools(…, tool_choice="any")` (LangChain шлёт OpenAI-совместимым `required`), на 400 про `tool_choice` — `auto` с запоминанием модели. `StructuredWriter` остаётся для шагов подготовки к собеседованию (026). |
| `graph.py` | Граф LangGraph (спека §4): типизированное состояние, узлы `schema`, `generate_sql`, `validate`, `execute`, `answer`, `give_up`, условные переходы, лимиты попыток и токенов, `RetryPolicy` на узлах LLM (429, 5xx, сеть), события хода работы через `get_stream_writer` (`stream_mode=["updates", "custom"]`). Зависимости (модель, песочница, подстановка) — в `config["configurable"]` / контексте, граф собирается один раз. Шаг `generate_sql` — диалог по протоколу инструментов (`dialog` в состоянии: ответ модели и `ToolMessage` на каждый её вызов); `decide` превращает ход модели в маршрут: `validate`, `lookup`, `give_up` или повтор (ход без пригодного вызова — попытка с ошибкой). Токены — из `usage_metadata` ответа. |
| `runs.py` | Журнал `analyst_runs`: старт, финиш (под `asyncio.shield`, как генерации писем), список, отметка «неверный». |
| `service.py` | Запуск целиком: проверки готовности (роль, пресет, ключ) → граф в отдельной задаче → очередь событий → NDJSON; остановка (реестр задач по id запуска) и отключение клиента отменяют задачу, запуск сохраняется `stopped`. Общий для API и CLI. |

Прочее:

- `llm/config.py`: `AnalystPreset` (`id`, `name`, `provider`, `model`, `params`, `prompts: {generate_sql, answer}`), `LlmConfig.analyst_presets`, `default_analyst_preset`; проверки как у пресетов писем. `llm/store.py`: запись этих ключей.
- `config/models.py`: `AnalystSettings` (`max_attempts` 1…10, `max_lookups` 0…10, `lookup_rows`, `statement_timeout` — `Duration`, `row_limit`, `answer_rows`, `max_run_tokens`); `Settings.analyst`.
- `config/env.py`: `analyst_db_password` (`VA_ANALYST_DB_PASSWORD`).
- Миграция `0026_analyst`: схема `analyst`, представления §3, роль `va_analyst` (`NOLOGIN`, если её ещё нет), права `USAGE` + `SELECT`, таблица `analyst_runs`. Откат: таблица и схема удаляются, роль остаётся (общая для всех баз сервера: стенды, тестовые базы).
- Миграция `0028_analyst_lookup` (правка спеки 2026-11-14): `analyst.vacancies` пересоздаётся (колонку в середину представления не добавить) с `updated_at`, `link_pending`, `link_score`, `hidden_at`, `priority`; `analyst.places` из `va.places`; `analyst_runs.lookups`. Откат возвращает представление 0026.
- Миграция `0032_analyst_hide_reasons` (правка спеки 2026-11-14, после 029): `analyst.vacancies` пересоздаётся с `hide_reasons`, `returned_at` из `vacancy_groups` после `hidden_at`. Откат возвращает представление 0028.
- `va db upgrade`: после миграций, если задан `VA_ANALYST_DB_PASSWORD`, — `ALTER ROLE va_analyst LOGIN PASSWORD …` (пароль через `format('%L')`). Без переменной роль не трогается: стенды на том же сервере не отключают аналитик рабочего приложения.
- API `api/routes/analyst.py` (спека §7.3); `PUT /llm` принимает `analyst_presets` / `default_analyst_preset`, а если их нет в теле — оставляет как есть (иначе `merge_into` стёр бы их при сохранении из старых форм).
- CLI `va ask` (спека §7.4).

## 2. Представления

Все значения — из `effective_metadata` (`md`); приведение типов только при подходящем `jsonb_typeof`, иначе `NULL` (кривое значение одной вакансии не должно ронять запрос). Списки и строки разворачиваются одинаково: строка — как список из одного элемента.

- `vacancies`: `vacancies` ⨝ `sources` ⨝ `vacancy_groups`; `company_id` — `company_names.norm = va_company_norm(md->>'company')`; `has_notes` — `vacancy_groups.notes <> ''`; `hidden_at`, `hide_reasons`, `returned_at`, `priority` — из `vacancy_groups`.
- `places`: `jsonb_array_elements(current_setting('va.places', true))` — пусто без переменной.
- `vacancy_skills`: элементы `md->'skills'` (объект — `name`, `extracted`, `optional`, `min_years`; строка — только имя).
- `vacancy_specializations`, `vacancy_work_formats`, `vacancy_places`, `vacancy_tags`, `vacancy_contacts`: `specialization`, `work_format`, `place`, `tags`, `contacts`.
- `vacancy_platform_fields`: `jsonb_each(md)` по ключам с точкой; `platform` — часть ключа до точки (поля площадки бывают и у TG-вакансии, открытой по ссылке, спека 005).
- `companies`, `sources`, `runs` — колонки из спеки.

## 3. Поток событий (NDJSON)

`{run_id}` → `{step}` → `{lookup: {n, before_attempt, dictionary, query, total, columns, rows, error}}`… и
`{attempt: {n, sql, reasoning, error, rows, empty}}`… →
`{result: {columns, rows, truncated}, sql, answer}` → `{done, status, tokens, duration_ms}` или
`{error}`. Запуск в БД — как в последнем событии.

## 4. Тесты

- `test_analyst_validate.py` — допустимые и опасные запросы (изменения в CTE, `INTO`, `pg_sleep`, `set_config`, `pg_catalog.*`, неизвестная таблица, два оператора, `$1`).
- `test_analyst_graph.py` — граф на фейковой модели (заглушка `bind_tools` поверх `GenericFakeChatModel`) и фейковой песочнице: ошибка → исправление, исчерпание попыток, пустой результат → одна повторная попытка, отказ модели, бюджет токенов; поиски: результат как ответ на вызов, лимит `max_lookups` (лишние отклоняются, инструмент больше не предлагается), смешанный ход, два `run_sql`, кривые аргументы, ошибка поиска, вызов из текста.
- `test_analyst_lookup.py` — сопоставление по синонимам и регуляркам реестров на своих реестрах, порядок, сборка справочников из строк запросов.
- `test_analyst_models.py` — `ToolWriter` (`any` → `auto`), разбор вызовов.
- `test_analyst_db.py` (маркер `db`) — представления на тестовых данных; роль (`SET ROLE va_analyst` в сессии — без смены пароля общей роли на чужом сервере) не читает `cv_profile`, `applications`, `llm_generations`, не пишет; таймаут; совпадение в `vacancy_match` равно `_matches` ленты; журнал и API на фейковой модели.
- `test_llm.py` / `test_config.py` — пресеты аналитика и настройки.
- `tests/evals/` (маркер `eval`, не запускается по умолчанию): `cases.yaml` (вопрос → эталонный SQL, порядок важен или нет) и прогон: N раз на кейс, доля совпадений результата, токены, время. Запуск — на стенде (копия dev-БД) с реальным ключом.

## 5. Фронтенд

- `api/analyst.ts` — типы, запросы, чтение NDJSON (как генерация письма).
- `pages/AnalystPage.tsx` (`/analyst`, пункт «Аналитик» в навигации): ввод, выбор пресета, ход работы, ответ (таблица со ссылками на вакансии/позиции, SQL с копированием), история с открытием сохранённого запуска и «Неверный ответ».
- `components/llm/AnalystPresets.tsx` на вкладке LLM: список пресетов (`ItemAccordion`), провайдер/модель/параметры (`ParamsEditor`), промпты шагов с «Встроенный», пресет по умолчанию.

## 6. Порядок

1. Зависимости, пресеты аналитика, настройки, переменная окружения.
2. Миграция с представлениями и ролью, синхронизация пароля в `va db upgrade`.
3. Валидатор, песочница, описание схемы, виртуальные таблицы совпадения.
4. Граф, модели, журнал, сервис.
5. API, CLI.
6. Фронтенд.
7. Evals и базовая линия.

## 7. Риски

- **Соответствие параметров пресета аргументам LangChain** у разных провайдеров. Проверка — живой запуск на стенде с ключом.
- **structured output у OpenAI-совместимых провайдеров** (DeepSeek, Kimi…): используется вызов инструмента (`method="function_calling"`) — поддерживается шире, чем `json_schema`.
- **Пароль роли в контейнере** появляется после `.env` и перезапуска `api`; до этого раздел объясняет, что задать.

## Базовая линия evals

Заполняется после первого прогона (критерий приёмки 2). Прогон — на стенде с ключом:

```
DATABASE_URL=…/va_stand_<worktree> VA_CONFIG_PATH=<worktree>/.stand/config/settings.yaml \
VA_DATA_DIR=<worktree>/.stand/data VA_ANALYST_DB_PASSWORD=<пароль стенда> ANTHROPIC_API_KEY=… \
EVAL_RUNS=3 uv run pytest -m eval tests/test_analyst_eval.py -s
```

Ожидаемая стоимость полного прогона (25 кейсов × 3) на Haiku 5.5 — ~$0.2: описание схемы ~2,3 тыс.
токенов, 2–4 вызова на вопрос.

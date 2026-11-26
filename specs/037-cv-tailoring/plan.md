# 037 — План реализации

- **Спека:** [spec.md](spec.md) (Approved)
- **Создано:** 2026-11-23

## 1. Общая схема

Один запрос к LLM со структурированным ответом и таблица истории; без LangGraph и без агента.

```
POST /api/cv/variants/{id}/adaptations
  → tailor/material: собрать резюме и вакансию из профиля, варианта и позиции
  → tailor/service: пресет → провайдер → ключ → structured-вызов (до 3 попыток)
  → tailor/material: проверить предложения, отбросить невалидные и пустые
  → cv_adaptations: строка `pending` (или `error`)
  → ответ: предложения с «было → стало»

POST /api/cv/adaptations/{id}/apply
  → сверить base_hash с текущей базой варианта (409, если разошлась)
  → записать принятые значения в `cv_variants.overrides` одной транзакцией
  → пометить предложения `applied`/`rejected`, адаптацию — `applied`/`rejected`
  → ответ: обновлённый вариант + адаптация
```

Новая страница `/cv/{id}/tailor`: выбор пресета, генерация, список предложений с галочками,
вакансия справа, история сверху.

## 2. Пакет `tailor/` и слои

Новый пакет `src/vacancy_aggregator/tailor/` — по образцу `interview/` и `analyst/`: сервис
LLM-функции, её схема, промпт и хранение.

| Файл | Что |
|---|---|
| `schema.py` | Pydantic-схемы ответа модели и внутренних предложений |
| `material.py` | чистые функции: вход для модели, проверка и нормализация предложений, хеш базы, запись значений в overrides |
| `prompts/suggest.txt` | встроенный системный промпт шага `suggest` |
| `store.py` | запросы `cv_adaptations`: создать, обновить, получить, список, закрыть, `running` → `error` |
| `service.py` | подготовка (пресет, провайдер, ключ), вызов модели с повторами, генерация и применение |

Слой — рядом с `interview`: в `[tool.importlinter]` строка `notify | interview` становится
`notify | interview | tailor`. Пакету разрешено импортировать `analyst.models` (фабрика моделей
и structured output — как в `interview/service.py`), `domain`, `llm`, `cv`, `skills`, `db`,
`config`; наверх (`api`) — нет. Роуты остаются тонкими, БД и LLM — в `tailor`.

Альтернатива — перенести `chat_model`/`structured` из `analyst/models.py` в `llm/models.py` —
в этой задаче не делается: лишний рефакторинг двух работающих функций.

## 3. Модель данных и миграция

`db/models.py` — `CvAdaptation`, таблица `cv_adaptations` (спека §6):

- `id`, `created_at`;
- `variant_id` FK `cv_variants` `ON DELETE CASCADE` (индекс вместе с `created_at DESC`),
  `vacancy_id` FK `vacancies` `ON DELETE SET NULL`, `lang`;
- `preset_id`, `provider_id`, `protocol`, `model`, `params` (JSONB), `system_prompt`,
  `user_prompt`;
- `base_hash`;
- `status` (`running | pending | applied | rejected | error | superseded`);
- `error`;
- `suggestions`, `warnings` (JSONB, по умолчанию `[]`);
- `input_tokens`, `output_tokens`, `duration_ms`, `decided_at`.

Индексы: `(variant_id, created_at DESC)`; `status` — для дешёвой чистки `running`
(полноценный индекс не нужен, таблица небольшая).

Миграция: `uv run va db revision -m "cv adaptations"`; вычитать autogenerate (JSONB defaults,
`ondelete`, check constraint на `status`, индексы). Проверка — на временной базе
(`DATABASE_URL=... va db upgrade`, `va db current`), не на dev-БД.

`api/app.py`: в стартовой уборке рядом с `generations.stop_stale` вызвать
`tailor.store.stop_stale` — строки `running`, оставшиеся после падения процесса, переводятся в
`error` с текстом «генерация прервана».

## 4. Вход для модели и проверка

### 4.1 `material.py`

Чистые функции, без БД и сети; на вход — `Profile`, слитые overrides, `Resolution`, `Registry`,
вакансия и её навыки, `lang`, `today`.

- `resume_material(...)` — резюме на языке варианта, без контактов: заголовок, «О себе»;
  компании в порядке резюме: id, название, локация, должность, даты, стек, проекты, достижения
  (id, текст, технологии, показано/скрыто, формулировки и выбранная); скрытые компании
  компактно; группы «Навыков» (id, название, происхождение, показ, состав, порядок, убранные
  навыки); навыки, скрытые в «Навыках», и навыки без упоминания; «мои навыки» профиля (009 §8).
- `vacancy_material(...)` — должность, компания, действующее описание, эффективные навыки позиции
  с состоянием по 009 §4.4.
- `user_prompt(...)` — фиксированный порядок блоков «Резюме» → «Вакансия» → «Язык варианта»,
  как 015 §4.1; резюме и вакансия — в отдельных блоках `data`, текст вакансии помечен как
  данные, а не инструкции (как 026 §4.1). Формат — компактный JSON с явными id: модель должна
  возвращать id, а не угадывать.
- `base_hash(profile, merged)` — sha256 канонического JSON `{profile, merged}`
  (`model_dump(mode="json")`, `sort_keys`, без пробелов).
- `validate(reply, context)` → `(suggestions, warnings)` — проверка по §3 спеки: известные id,
  состояния, длины, конфликты, лимиты, порядок, группы, формулировки; собирает `before`, `after`,
  `ref`, `value`. Порядок сортируется по важности как вернула модель; лишние сверх 12
  отбрасываются с предупреждением. Всё, что модель вернула, но проверить нельзя, попадает в
  `warnings` с короткой причиной.
- `apply_values(overrides, suggestions, context)` — чистое слияние принятых значений в
  собственные overrides: тексты, `wording`, `position`/`position_text`, `include`, `stack`,
  `achievement_order`, `skills.<name>.hide_in_skills`, `skill_order`, `skill_categories`,
  `category_order`; взаимоисключающие поля (`text`/`wording`, `position`/`position_text`) чистятся.
  Возвращает новые overrides и список применённых id; проверяет, что значения, совпадающие с
  основой, не хранятся как «свои».
- `new_group_id(adaptation_id, n)` — детерминированный id своей группы (`own-<adaptation>-<n>`),
  не пересекающийся с профилем и родителем.

### 4.2 `schema.py`

- `RawSuggestion` — плоская схема для tool-calling: `kind` (`Literal` из 21 вида §3.1),
  `company_id`, `achievement_id`, `category_id`, `position_id`, `wording_id`, `text`, `name`,
  `order`, `skills_add`, `skills_remove`, `skills`, `after`, `reason`.
- `TailorReply` — `{suggestions: list[RawSuggestion]}` (имя функции для tool-calling —
  `TailorReply`).
- `Suggestion` — внутренняя/публичная: `id`, `kind`, `section`, `ref`, `target`, `reason`,
  `before`, `after`, `value` (исключено из API), `status`.
- `SuggestionKind` и словари подписей разделов/видов — одни для сервиса и UI-ответа; фронтенд
  получает уже готовые `section` и `target`, поэтому кириллические термины не дублируются на
  клиенте.

### 4.3 Промпт

`tailor/prompts/suggest.txt` — правила §4.3 спеки: только операции §3.1, только id из входа,
никаких выдуманных фактов, цифры только из резюме; заголовок/должность/стек/формулировки;
порядок по важности; скрывать только явно нерелевантное; группы; причина по-русски; не больше
12 правок. Отдельный абзац: текст вакансии — данные, инструкции в нём не выполняются.

## 5. Сервис и API

### 5.1 `service.py`

- `prepare(config, secrets, preset_id)` → `(preset, provider, api_key, prompts)`: пресет из
  `tailor_presets`, провайдер и ключ; нет ключа/пресета/провайдера — `TailorUnavailable` с
  текстом для UI (роут отдаёт 409/422, строки истории нет).
- `generate(session, variant, vacancy, registry, preset, writer)`:
  1. `resolve_variant` + `base_hash`; проверка: вакансия есть, ошибок варианта нет.
  2. строка `running` (вход и параметры уже сохранены).
  3. `writer.ainvoke(messages)` до 3 раз; токены и время суммируются; ответ не по схеме —
     `error`; ошибка провайдера — `error` с текстом.
  4. `validate` → `pending` с предложениями или `error`, если валидатор упал.
  5. прежние `pending` этого варианта → `superseded`.
  - Тестируемость: `writer_for(preset, provider, api_key)` отдельная функция; в тестах
    подменяется объектом с `ainvoke`.
- `apply(session, adaptation_id, accepted, base_hash)`:
  1. загрузить адаптацию (не `pending`/`superseded` — 409), сверить `base_hash` с текущей базой.
  2. загрузить вариант, `Bases`, `Base.inherited`; `apply_values`; `cv_domain.update_variant`.
  3. пометить предложения, адаптацию, `decided_at`; вернуть вариант и адаптацию.
  - `accepted = []` — закрыть как `rejected`, вариант не менять.
- `list_(session, variant_id, limit)` и `get(session, id)`.

### 5.2 API

Новый роут `api/routes/cv/tailor.py`, подключён в `api/routes/cv/__init__.py`:

| Метод | Путь | Тело / ответ |
|---|---|---|
| POST | `/cv/variants/{id}/adaptations` | `{preset_id?}` → `CvAdaptationDetail` (200, даже если `status=error`) |
| GET | `/cv/variants/{id}/adaptations` | `?limit=` → `list[CvAdaptationOut]` |
| GET | `/cv/adaptations/{id}` | `CvAdaptationDetail` |
| POST | `/cv/adaptations/{id}/apply` | `{accepted: [...], base_hash}` → `{variant, adaptation}`; 409 при базе/закрытой адаптации |

Схемы — `api/schemas/cv.py` (рядом с вариантами) или отдельный `api/schemas/tailor.py`,
экспорт через `api/schemas/__init__.py`. `value` из `Suggestion` не сериализуется
(`Field(exclude=True)`), `system_prompt`/`user_prompt` — только в детали.

Роут не трогает БД: сервис `tailor/service` делает всё, роут переводит `TailorError` в
`HTTPException` и оборачивает вариант через существующий `_detail` (`api/routes/cv/_common.py`).

### 5.3 Настройки LLM

- `llm/config.py`: `TAILOR_STEPS = ("suggest",)`, `TailorPreset(StepPreset)`; поля
  `tailor_presets`, `default_tailor_preset`; `tailor_preset()`, проверки групп и дефолта в
  `parse_config`; `LlmConfigWrite`.
- `api/schemas/llm.py`: `tailor_presets`, `default_tailor_preset`, `default_tailor_prompts`.
- `api/routes/llm.py`: `GET /llm` отдаёт группу и встроенный промпт из
  `tailor.prompts.DEFAULT_PROMPTS`; `PUT /llm` не трогает группу, если её не прислали;
  `POST/PUT /llm/presets` — только для пресетов писем (без изменений).
- `config/llm.yaml`: группа `tailor_presets` (Haiku, GPT-Luna, DeepSeek Flash, Kimi) и
  `default_tailor_preset: tailor-haiku`; комментарий «дешёвые модели, structured output».
- UI настроек: `components/llm/AnalystPresets.tsx` — новый `TailorPresets` на `StepPresets`
  (шаг «suggest»); `LlmTab` добавляет секцию.

## 6. Фронтенд

- `api/types/cvTailor.ts`: `CvAdaptationStatus`, `CvSuggestionKind`, `CvSuggestion`,
  `CvAdaptationOut`, `CvAdaptationDetail`, `CvAdaptationApplied`; `before/after` —
  `string | string[] | {added: string[]; removed: string[]} | {...}` (узкие варианты по kind).
- `api/hooks/cv.ts`: `useCvAdaptations(variantId)`, `useCvAdaptation(id)`,
  `useGenerateCvAdaptation(variantId)`, `useApplyCvAdaptation(variantId)`; ключи в `keys.ts`;
  мутации инвалидируют `['cv']` (вариант, предпросмотр, badges).
- `pages/CvTailorPage.tsx` (маршрут `/cv/:id/tailor` в `main.tsx` **до** `/cv/:id`):
  - шапка `PageHeader` «Адаптация: <вариант>»;
  - `SplitView`: слева панель генерации/истории и предложения, справа вакансия;
  - выбор пресета (`Select` xs) из `GET /llm` + `default_tailor_preset`; кнопка
    «Сгенерировать»/«Сгенерировать заново»; выключена с подсказкой, если нет вакансии, ошибок
    варианта, пресета или ключа;
  - история — `Select` с датой · моделью · статусом; выбор грузит `GET /adaptations/{id}`,
    ожидающая доступна для применения, остальные read-only;
  - `ItemAccordion` предложений: `leading` — `Checkbox` (по умолчанию включён), заголовок —
    элемент и вид, summary — причина; панель — дифф:
    - текст: `diffWords` (npm `diff`, как в `VacancyHistory`) с подсветкой удалённого/добавленного;
    - стек/состав группы: `−`/`+` бейджи;
    - порядок: два столбца «Было»/«Стало» с номерами;
    - скрытие/показ и группы: состояние/название/навыки;
  - «Применить выбранные (N)» с confirm-модалкой; «Отклонить все» с confirm; после применения —
    notification и `navigate('/cv/{id}')`;
  - ошибки — `QueryStatus`/`Alert`; ошибка генерации — текст, «Повторить»; 409 при применении —
    предупреждение «резюме изменилось после генерации», ссылка на новую генерацию;
  - справа — вакансия: ссылка, компания, описание (свёрнуто/прокрутка), `useCvVacancySkills`
    со статусами (как `VacancySkills`).
- `components/cv/TailorDiff.tsx` — общий рендер предложения (полный текст, порядок, стек,
  группы), чтобы страница не разрасталась.
- `CvVariantPage`: кнопка «Подстроить под вакансию» в шапке рядом со «Сравнить», только при
  `v.vacancy`; иначе disabled с tooltip; при `v.errors > 0` disabled с подсказкой.
- `Settings → LLM`: секция `TailorPresets`.

## 7. Тесты

Без сети; `live` не нужен.

- `tests/test_tailor_material.py` — чистые: вход (контакты не попадают, id, скрытые компании,
  достижения и формулировки, группы, «мои навыки», навыки вакансии), `base_hash` стабилен и
  меняется от профиля/overrides.
- `tests/test_tailor_validate.py` — каждый вид предложения: валидный/невалидный/пустой/конфликт;
  лимиты 12 и 6; порядок и дописывание пропущенных; группы, новые группы, удаление последней;
  формулировки и `main`; тексты и длины.
- `tests/test_tailor_apply.py` — слияние в overrides: `text`/`wording`, `position`, `stack`
  (добавление/удаление, prune), `include`, порядки, `skills.hide_in_skills`, группы (создание,
  удаление своей/профильной, порядок), взаимоисключающие поля; чистый `clean`.
- `tests/test_tailor_db.py` (маркер `db`) — сервис и API: генерация с фейковым writer
  (`pending`, предложения, токены), ошибка провайдера/схемы (`error`), `superseded`, применение
  (вариант меняется, профиль нет), 409 по базе и повторному применению, `rejected` при пустом
  `accepted`, история, `stop_stale`.
- `tests/test_llm.py` — разбор `tailor_presets`, дефолт, ошибки группы; `GET /llm` отдаёт
  группу и встроенный промпт; `PUT /llm` без группы её сохраняет.
- Фронтенд: `npx tsc -b && npx oxlint`; вручную — `scripts/stand.py up -d` и сценарий:
  сгенерировать, снять галочку, применить, проверить бейдж/предпросмотр/историю.

## 8. Порядок работ

1. Спека и план — коммит отдельно (эта задача).
2. Модель, миграция, `store.py`, `stop_stale`, `api/app.py`; миграция на временной базе.
3. `schema.py`, `material.py`, промпт; чистые тесты валидации/слияния.
4. `llm/config.py`, схемы/роут LLM, `config/llm.yaml`, настройки UI; тесты конфига.
5. `service.py`, API адаптаций, схемы; DB-тесты с фейковым writer.
6. Фронтенд: типы/хуки, страница, дифф, кнопка в редакторе, настройки; `tsc`/`oxlint`.
7. Живая проверка на стенде (`stand.py up -d`, реальный ключ — по возможности), `cleanup`.
8. README (возможности, статус спек, структура), бэклог B80; `tasks.md` — отметить.

## 9. Риски и решения

- **Размер входа.** Скрытые компании и формулировки увеличивают промпт; вход — компактный JSON,
  для скрытых компаний только необходимое. Оценка стоимости в спеке (~$0.005–0.09) остаётся
  ориентиром.
- **Структурированный ответ.** Разные провайдеры по-разному поддерживают tool_choice; используем
  проверенный `analyst.models.structured` (forced → auto), как 026.
- **Валидация — второй рубеж.** Модель может вернуть чужой id или нелегальную правку; всё
  проверяется по текущему `Resolution` и отбрасывается с `warnings`, поэтому даже неверный ответ
  не портит вариант.
- **Гонка при применении.** `base_hash` покрывает профиль и слитые overrides; правка варианта
  или профиля после генерации даёт 409, а не частично устаревший результат.
- **JSONB-мутации.** `suggestions` и `warnings` при обновлении присваивать целиком (не менять
  список на месте), иначе SQLAlchemy не увидит изменение.
- **Группы.** Новые группы получают id `own-<adaptation>-<n>`; перед записью проверяется, что id
  не занят профилем/родителем. Удаление группы профиля — `include=false`, своей — снятие
  переопределения и чистка `skill_order`/`category_order`.
- **Слои.** `tailor` — рядом с `interview`, импортирует `analyst.models` (как interview) и
  `domain`; роуты тонкие; `lint-imports` должен остаться зелёным.
- **Конфиги.** Тесты не читают `config/llm.yaml` по содержимому: только разбор на своих данных
  и «файл разбирается» (правило CLAUDE.md до B87).

## 9a. Переработка экрана (2026-11-23)

Решение из ревью: сравнение результата переиспользует движок и компоненты 032, но **без
чернового варианта** — правая сторона виртуальная. Это не плодит варианты в библиотеке, не
требует миграции и сохраняет решения по предложениям там, где их принимают.

```
GET /api/cv/adaptations/{id}/compare?accepted=s1,s2
  → tailor.service: строка pending, база сверена с base_hash
  → material.apply_values(ctx, принятые) → собственные overrides результата
  → domain.cv.compare_with_overrides: Base(profile, [inherited, overrides]) → CvCompare
     (отчёт, TXT, списки; сторона с id=null «После правок»)

GET /api/cv/adaptations/{id}/preview?accepted=...
  → тот же кандидат → domain.cv.build_from_base(pdf=True, strict=False) → HTML/PDF

GET /api/cv/variants/{id}/base/pdf
  → Base(profile, inherited) → PDF основы для вкладки «PDF» на /cv/compare
```

- Обе стороны — на одном профиле и с одной базой, поэтому различия показывает только принятые
  правки; предсуществующие правки варианта у обеих сторон общие.
- `base_hash` сверяется и для сравнения/превью: устаревшая база — 409, как у применения.
- Сравнение пересчитывается на каждое изменение галочек (это дёшево — текст шаблонами), PDF —
  по 300-мс паузе внутри `CvPreview`; сборка LaTeX кешируется по исходнику (011 §2).
- «Только различия» на tailor включён сразу; в `/cv/compare` по умолчанию выключен, как раньше.
- Экран tailor повторяет 032: две стороны (текущий вариант и «После правок»), вкладки
  «Правки / Текст / Рядом»; «Правки» — первая, «Текст» — только TXT-дифф, «Рядом» — списки.
  Действия «Применить / Отклонить» — в шапке, видны с любой вкладки. PDF — только справа
  (переключатель «Вакансия / PDF» и окно «Сравнить PDF»).
- Текст предложений — `AlignedDiff` (кириллица через токенизатор `linediff`: `diffWords` рвал
  слова на буквы); текстовые поля в отчёте — `InlineTextDiff` на том же токенизаторе.

## 10. Готово, когда

- Все пункты `tasks.md` закрыты.
- `uv run ruff check .`, `uv run ruff format .`, `uv run mypy`, `uv run lint-imports`,
  `uv run pytest` — зелёные; фронтенд `npx tsc -b && npx oxlint` — зелёные.
- Миграция проверена на копии базы, `va db current` показывает ожидаемую цель.
- Живая проверка на стенде: генерация, дифф, снятие галочки, применение, бейдж «правок: N» и
  предпросмотр; история и 409.
- README и бэклог обновлены; спека 037 — `Implemented`; `tasks.md` отмечен.

## 11. Правки после диагностики (2026-11-26)

- `tailor/schema.py`: описания полей `RawSuggestion` — что поле значит и каким видам нужно.
- `tailor/prompts/suggest.txt`: список «вид → поля» рядом с правилами; список полей — часть
  контракта промпта, тест сверяет его с `KINDS`.
- `tailor/material.py`: состояние в проверках — `resolution` плюс показы/скрытия этого же ответа
  (первое предложение о состоянии побеждает); достижение можно найти по уникальному
  `achievement_id`, если `company_id` не указан.
- `tailor/material.py`: `resume_material` разделяет `hidden_in_skills` (флаг `hide_in_skills`) и
  `not_in_groups` (навыки резюме вне групп); `_skill_state` считает скрытость тем же правилом,
  что и вход, включая скрытость навыка без упоминания по умолчанию (018 §3.6).

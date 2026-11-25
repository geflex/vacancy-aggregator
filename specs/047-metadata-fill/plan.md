# 047 — План

- **Спека:** [spec.md](spec.md) (Approved)
- **Создано:** 2026-11-25
- **Связь:** #134 (логика и карточка), #173 (команда в чате — отдельно, использует этот же сервис)

## 1. Модули и слои

Новый пакет `metadata` — на слое `notify | interview | tailor`: он вызывает LLM и домен, но не
чат и не API. В `[tool.importlinter]` добавляется `metadata` в эту строку. Чистые правила
(схема, нормализация, сборка входа, `keep_filled`) не ходят в БД; запись — в `domain/`.

| Модуль | Что |
|---|---|
| `metadata/schema.py` (новый) | `MetadataFillReply`, `RawSkill`, `reasons`; разбор ответа и отбрасывание неизвестных полей |
| `metadata/prompts.py` (новый) | встроенный промпт шага `fill` (spec §4.4) |
| `metadata/material.py` (новый, pure) | вход запроса: заголовок, данные площадки, описание с обрезкой 12 000, текущие `source_metadata`, справочники; нормализация ответа (CEFR, страны, навыки, специализации) |
| `metadata/service.py` (новый) | `prepare` (пресет/провайдер/ключ), `writer_for`, вызов до трёх попыток, токены/время, `FillUnavailable`/`FillError` |
| `domain/metadata_fill.py` (новый) | выборка вакансии, сборка предложений (сравнение с текущим, пропуск ручных), применение, возврат поля; правило `remote_country`↔`work_format`; `position_sync` и индексы |
| `domain/source_metadata.py` | `keep_filled(old_source, old_origin, previous, new_source, new_origin)` — чистая функция переноса `llm`-полей и обновления `filled_previous` |
| `domain/vacancies.py` | порядок `build_source_metadata` → `apply_remote_country` → `keep_filled` → `apply_place` в upsert и `reextract_one` |
| `llm/config.py` | `METADATA_STEPS = ("fill",)`, `MetadataPreset(StepPreset)`, `metadata_presets`, `default_metadata_preset`, перекрёстные проверки |
| `db/models.py` | `Vacancy.filled_previous` (`JSONB`, default `'{}'`) |
| `db/migrations/versions/0045_*.py` | колонка `filled_previous`; вычисляемые колонки не меняются |
| `api/schemas/metadata_fill.py` (новый) | `FillOut`, `FillFieldOut`, `FillApply`, `FillResultOut` |
| `api/routes/vacancies/fill.py` (новый) | `POST /metadata/fill`, `POST /metadata/fill/apply`, `DELETE /metadata/fill/{field}` |
| `api/routes/vacancies/__init__.py` | подключить роутер `fill` |
| `frontend/src/api/types/llm.ts` | `metadata_presets`, `default_metadata_preset` |
| `frontend/src/api/types/vacancies.ts`, `api/hooks/*` | типы предложений/применения/возврата и хуки |
| `frontend/src/components/llm/MetadataPresets.tsx` (новый) | секция `StepPresets` для дозаполнения |
| `frontend/src/components/llm/LlmTab.tsx` | вывести секцию рядом с остальными |
| `frontend/src/components/MetadataFillModal.tsx` (новый) | модалка: пресет, таблица диффа, применение |
| `frontend/src/pages/VacancyPage.tsx` | кнопка «Дозаполнить» в заголовке блока «Метаданные» |
| `frontend/src/components/MetadataTable.tsx` | метка «дозаполнено», «на площадке: …», «вернуть исходное» |

## 2. Пресеты и настройки

```python
METADATA_STEPS = ("fill",)

class MetadataPreset(StepPreset):
    STEPS = METADATA_STEPS
```

`LlmConfig` получает `metadata_presets: list[MetadataPreset]` и
`default_metadata_preset: str | None`; `parse_config` проверяет провайдера и default. `config/llm.yaml`
дополняется разделом из спеки §5.1 и `default_metadata_preset` (пусто — секции нет, дозаполнение
недоступно).

`StepPreset` уже поддерживает `prompts` по шагам и UI-редактор промпта; отдельного формата не
нужно. `MetadataPresets.tsx` описывает `StepPresetKind` по образцу `AnalystPresets.tsx`:
`presets`, `defaultId`, `builtIn`, `body` для `PUT /llm`.

## 3. Вызов LLM

`service.prepare(config, secrets, preset_id)` — как `tailor.prepare`: пресет по умолчанию/первый,
провайдер, ключ; `FillUnavailable` с текстом для UI (409). `writer_for` — `structured(model,
MetadataFillReply)`; для Anthropic/OpenAI это вынужденный вызов инструмента, для отказавших
моделей — `auto` и разбор вызова/JSON (как 025 §6.1).

`fill(session, vacancy, prepared, writer)`:

1. `material.build_input(vacancy, effective/source metadata, registries, worlds)` — pure.
2. `system = preset.prompts.get("fill") or DEFAULT_PROMPT`.
3. До `ATTEMPTS = 3`: `writer.ainvoke([SystemMessage, HumanMessage])`; ошибки провайдера —
   последняя в ответ; `parsed is None` — попытка с ошибкой; токены суммируются.
4. `material.normalize(reply, vacancy, registries)` → предложения и предупреждения; невалидные
   поля отбрасываются.
5. Ответ — без записи в БД; `FillError(502, ...)`, если все попытки без результата.

Описание: `vacancy.effective_description` (ручная правка описания — тоже текст, который видит
пользователь), обрезка до 12 000 с пометкой. Текущие значения — `source_metadata` без manual.

## 4. Данные и merge

Миграция `0044 → 0045`: `ALTER TABLE vacancies ADD COLUMN filled_previous jsonb NOT NULL DEFAULT '{}'`.
Модель: `filled_previous: Mapped[dict[str, Any]]`. Форма: `{field: {"value": ..., "origin": ...}}`;
для `skills` — прежний полный список.

`keep_filled` (pure, в `domain/source_metadata.py`):

```python
def keep_filled(
    old_source: dict[str, Any], old_origin: dict[str, Any],
    previous: dict[str, Any],
    new_source: dict[str, Any], new_origin: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]
```

- для каждого `field` со старым `origin == "llm"`:
  - `skills` — `added = старые имена − previous["skills"]`; новый список = навыки нового сбора +
    `added` (канон, без повторов, детали существующих — от нового сбора); `origin = llm`;
  - остальные — значение и `origin = llm` переносятся как есть; если в новом сборе есть
    значение (platform/extracted) и оно отличается — `previous[field] = {value, origin}`.
- возвращает новые `source_metadata`, `metadata_origin`, `filled_previous`.

Вызывается в `upsert_vacancy` (для `existing`, до `apply_place`, после `apply_remote_country`) и в
`reextract_one`. Для новых вакансий — no-op. `apply_place` идёт последним и видит llm-локацию.

Применение (`domain/metadata_fill.py`):

- `propose(session, vacancy)` — vacancy, ручные поля, diff; для `skills` — объединение.
- `apply(session, vacancy, values)`:
  - поля из `manual_metadata` — в `skipped_manual`;
  - `validate_value`, канон навыков/стран, проверка `remote_country` по итоговому `work_format`;
  - любое невалидное — 422, ничего не пишется;
  - `filled_previous` заполняется только первым непустым прежним значением;
  - `source_metadata[field]`, `metadata_origin[field] = "llm"`;
  - `location` → `apply_place`; `position_sync.touch/apply`; индексация не нужна (поля не
    заголовок/описание), но `store_similar`/hide watch не запускаются.
- `reset(session, vacancy, field)` — восстановить `filled_previous[field]` или удалить ключ;
  `skills` — список; `location` → `apply_place`; `position_sync`; вернуть новые метаданные.

## 5. API

```python
class FillFieldOut(BaseModel):
    field: str; before: Any; before_origin: str | None; after: Any; reason: str
class FillOut(BaseModel):
    fields: list[FillFieldOut]; preset_id: str; provider_id: str; model: str
    input_tokens: int; output_tokens: int; duration_ms: int; warnings: list[str]
class FillApply(BaseModel):
    values: dict[str, Any]
```

Роуты — только вызовы домена (027): `POST /metadata/fill` (тело `{preset_id?}`),
`POST /metadata/fill/apply`, `DELETE /metadata/fill/{field}`. Ошибки: 404/409/422/502 из спеки.
Схема ответа применяется к `GET /vacancies/{id}` (существующий `VacancyDetail` отдаёт
`metadata_origin` — новых полей в карточке не нужно).

## 6. Интерфейс

- `VacancyPage`: кнопка «Дозаполнить» в `Group` заголовка «Метаданные», `size="xs"`,
  `variant="light"`; доступность — из `GET /llm` (`metadata_presets`, ключи провайдеров).
- `MetadataFillModal`: `Select` пресета, «Запустить ещё раз», `Table.ScrollContainer` с
  галочками, «было», «стало», причина; `Alert` ошибки; токены/время; «Применить выбранное».
  Состояние — локальное; предложения не кешируются.
- `MetadataTable`: для `metadata_origin[field] === 'llm'` — бейдж «дозаполнено», кнопка
  «вернуть исходное» (`modals.openConfirmModal`), подпись «на площадке: …» из
  `filled_previous`, если значение отличается. Ручная правка работает как раньше.
- `tsc -b`/`oxlint`; поля `xs`, таблица на панели, горизонтальная прокрутка (001 §8.0).

## 7. Тесты

- `tests/metadata/test_schema.py` — разбор ответа, лишние поля, пустые значения, `reasons`.
- `tests/metadata/test_material.py` — вход и обрезка, нормализация CEFR/стран/навыков,
  специализации, дедупликация.
- `tests/domain/test_source_metadata.py` — `keep_filled`: перенос llm, обновление previous,
  навыки, отсутствие старых данных.
- `tests/domain/test_metadata_fill.py` — предложения, пропуск ручных, применение/возврат,
  `filled_previous` не затирается, `remote_country` без remote, `location` → place.
- `tests/api/test_metadata_fill.py` — с подменённым writer: успех, 409 без пресета/ключа, 422,
  502 после попыток, токены; роуты без SQLAlchemy (lint-imports).
- `tests/llm/test_config.py` (на временных файлах) — новый раздел, неизвестный шаг, default.
- `tests/domain/test_vacancies.py` / `test_recheck.py` — upsert/`reextract_one` не теряют llm.
- `tests/domain/test_merge.py` — llm = tier 2.
- Фронт: типы и хуки — `tsc -b`; окно — без сетевых тестов.

## 8. Риски

- **`llm` в `source_metadata`** видят все читатели: merge позиций, ревизии, скрытие, поиск.
  Ревизии уже фильтруют `platform`; tier 2 даёт нужное поведение. Проверить `hide_reasons` и
  фасеты на копии БД.
- **Пересборка**: пропустить `keep_filled` в одной из точек записи — значение потеряется.
  Тесты на upsert, `reextract_one`, `va extract`, смену версии словарей.
- **Навыки**: сложнее остальных полей; вынести в отдельную функцию и покрыть тестами на
  платформенные + llm + правила.
- **Инъекции**: описание — данные; модель не имеет инструментов, кроме обязательной схемы;
  запись только по подтверждению через API.
- **Стоимость**: один вызов на вакансию, до трёх попыток; без Batch API. Токены — в ответе,
  деньги — #162.

## 9. Порядок работ

1. Спека 047 и правки 001/043/006/015/025/028 (этот PR).
2. `llm.yaml`: `MetadataPreset`, `metadata_presets`, тесты конфига; секция настроек LLM.
3. `metadata/`: схема, промпт, вход, нормализация, сервис; тесты.
4. Миграция `filled_previous`, модель, `keep_filled`, upsert/`reextract_one`; тесты.
5. Домен/API дозаполнения; тесты с подменённым writer.
6. Фронт: модалка, кнопка, метка/возврат; `tsc -b`, `oxlint`.
7. `ruff check`, `ruff format --check`, `mypy`, `lint-imports`, `pytest`; живая проверка на стенде
   (копия dev-БД), затем README.

# 027 — План

## 1. Порядок работ и PR

Короткие PR, каждый следующий — от предыдущей ветки (стек), мёрдж по порядку:

| PR | Ветка | Что |
|---|---|---|
| A | `worktree-arch-refactor` | спека, план; §2 — синхронизация позиций без хуков |
| B | `arch-layers` | §3.2 — общие модули, без циклов; import-linter с контрактом слоёв |
| C | `arch-routes` | §3.1 — SQL из роутов в сервисы; контракт «роуты без sqlalchemy» |
| D | `arch-split-backend` | §4 — разрезка крупных модулей backend |
| E | `arch-split-frontend` | §4 — разрезка `types.ts`, `hooks.ts`, страниц резюме |

Проверка «поведение не изменилось» (§5): до начала — снимок ответов GET-эндпоинтов со стенда
`main` на копии dev-БД (`scripts/api_snapshot.py`, не в git — в `$CLAUDE_JOB_DIR`), после каждого
PR — тот же снимок со стенда ветки и сравнение.

## 2. Синхронизация позиций (§2)

Модуль `domain/position_sync.py`:

```python
def new_vacancy(session, vacancy) -> None      # session.add + своя позиция (006 §2) + компания
def touch(session, *vacancies) -> None         # позиции вакансий затронуты, их компании — в реестр
def touch_groups(session, *group_ids) -> None  # позиция затронута (смена состава, resolutions)
async def apply(session) -> None               # flush; пересчёт помеченных; ensure компаний; flush
def apply_sync(session) -> None                # то же для sync-кода (run_sync)
```

Пометки — в `session.info["position_sync"]`. `apply` берёт `group_id` вакансий **после** flush
(вакансия могла сменить позицию), пересчитывает `refresh_sync` и передаёт в `ensure_sync`
компании помеченных вакансий и пересчитанных позиций — как делал хук.

Места вызова:
- `domain/vacancies.upsert_vacancy` — `new_vacancy` / `touch` при изменении; `reextract`,
  пакетный `reextract` — `touch` изменённых; `apply` перед возвратом.
- `domain/groups` — функции уже зовут `refresh`; `link` / `unlink` / `_repair` / `confirm*` /
  `set_canonical` переходят на `touch*` + `apply`; `refresh(session, id)` остаётся как
  «пометить и применить» для одной позиции.
- `domain/autolink` — после `link_pending = True`.
- Роуты: `vacancies.patch_metadata` / `reset_field`, `positions` (resolutions), `places.rename_manual`
  (в PR C уходят в сервисы вместе с вызовами).
- `domain/deletion` — уже `repair_groups`.

Проверочный listener (§2.3) — `tests/position_check.py`, ставится из `conftest.py` на класс
`Session`: на `before_flush` по логике прежнего хука копит затронутые позиции и компании, на
`before_commit` и в конце теста (фикстура `session` без коммита — явная проверка в teardown)
сравнивает `merged` / `confirmed_metadata` / `conflicts` каждой с `merging.merge(...)` по текущим
вакансиям, а компании — с реестром; расхождение — `AssertionError` с id позиции. Проверяется
**результат**, а не пометки: ловит и забытый `apply`.

Тесты, создающие `Vacancy(...)` напрямую (~16 мест), переходят на `position_sync.new_vacancy`;
тесты, правящие метаданные вакансии сами (они тоже писатели), зовут `touch` + `apply`.
`before_commit` срабатывает до финального flush коммита, поэтому проверка сама делает flush и
идёт на каждом коммите. Сама проверка покрыта тестом (`test_position_sync_db.py`).

## 3. Слои (§3.2–§3.4)

- `vacancy_aggregator/vacancy.py`: `NormalizedVacancy`, `StoredVacancy`; `connectors/base.py`
  реэкспортирует.
- `vacancy_aggregator/telegram_links.py` ← `connectors/telegram_links.py` (старое имя —
  реэкспорт).
- Цикл `notify ↔ runs` (найден при подготовке): `runs/batch.py` (`run_batch` — запуск
  источников + уведомление) зовут только CLI и воркер; он переезжает в `scheduler/batch.py`,
  и `runs` больше не импортирует `notify`.
- `domain/fields.py` (словарь нормализованных полей, без зависимостей) нужен коннекторам
  (`skill_list`, `seniority_from_title`) → `vacancy_aggregator/fields.py`.
- `llm` зависит только от `config` и `cv`, а `domain/cv_library` берёт из него `pdf_text`:
  в контракте `llm` — ниже `domain` (уточнение §3.3, код не меняется).
- `connectors/telegram_links.py` и `domain/fields.py` переезжают без реэкспорта по старому имени:
  импортёров немного, они правятся сразу.
- Итоговые слои (`pyproject.toml`): `cli` → `api | scheduler` → `notify | interview` →
  `analyst | runs` → `domain` → `connectors | companies | similarity | llm | extract | matching` →
  `cv | places | specializations` → `skills | db` → `config` → `telegram_links | vacancy | fields`.
  Дополнительно `forbidden`: `connectors` не импортируют `db` и `sqlalchemy` (инвариант CLAUDE.md).
- import-linter: `[tool.importlinter]` в `pyproject.toml`; контракт `layers` по §3.3 с
  уточнением по факту импортов; `forbidden` для `api.routes` → `sqlalchemy` (кроме
  `sqlalchemy.ext.asyncio`) — добавляется в PR C, когда роуты очищены. Хук pre-commit
  `lint-imports` (local, `uv run lint-imports`).

## 4. Роуты (§3.1)

Для каждого роута — функции в профильном модуле `domain/` с тем же SQL, что был в роуте:
`saved_filters`, `facets` (фасеты ленты), `vacancy_views` (лента, карточка, массовые действия,
дедупликация), `board` (доска откликов), `positions`, `companies`, `places`, `skills`,
`specializations`; расширены `sources`, `deletion` (список исключений), `applications`
(ссылки на резюме отклика), `cv`, `cv_library`, `cv_documents`, `vacancies.find`.

- Ошибки: `domain/errors.py` — `NotFound` / `Conflict` / `Invalid`, обработчик в `api/app.py`
  отдаёт 404 / 409 / 422 с телом `{"detail": ...}`, как `HTTPException`. Где текст 404 у роутов
  разный («vacancy not found» / «вакансия не найдена»), домен только ищет (`find` → `None`),
  а текст остаётся в роуте.
- Типы сессии для помощников роутов — `Session`, `SessionFactory` из `api/deps.py`.
- Проверка: контракт import-linter `forbidden` (`api.routes` → `sqlalchemy`, только прямые
  импорты) и тест `tests/test_layers.py` — вызовы на `session` (`execute`, `scalars`, `get`,
  `add`, `delete`, `flush`, `refresh`…) в `api/routes` запрещены.
- Сверка: 159 GET-ответов на стенде и схема OpenAPI совпадают с `main`.

## 5. Разрезка (§4)

`git mv` модуля в пакет, перенос разделов в подмодули без правки тел функций, `__init__.py`
реэкспортирует публичные имена (`__all__`), чтобы внешние импорты и `monkeypatch` в тестах
продолжали работать. Для `monkeypatch.setattr(module, ...)` — проверить, что тесты патчат
модуль, где имя используется.

## 6. Риски

- Изменение момента пересчёта (раньше — на каждом flush, теперь — в `apply`): код, читающий
  `group.merged` между записью и `apply`, увидит старое. Ищется по чтениям `merged` /
  `confirmed_metadata` / `conflicts` в той же операции; ловится тестами и снимком API.

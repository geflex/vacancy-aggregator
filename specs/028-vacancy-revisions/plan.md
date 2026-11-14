# 028 — План: история вакансии на площадке

## 1. Модули

### Входные данные коннекторов (§3.5)

- `NormalizedVacancy.inputs: dict | None` — входные данные вакансии, JSON. Корень —
  `{"parser": <ключ>, "fetched_at": iso, ...}`; содержимое — по ключу:
  - веб-площадки (`hh`, `talanto`, `hirify`, `rvc`, `habr`, `geekjob`, `getmatch`):
    `{"detail": html, "card": {"html": …} | {"fields": …}}`. Карточка из выдачи — её HTML
    (`Card.html`, outer HTML узла из `parse_cards`); карточка, собранная `fetch_one` из сохранённой
    вакансии, — её поля;
  - `telegram`: `{"posts": [TgPost.to_json()], "target": url, "is_group_chat", "is_private"}`;
  - `telegraph`: `{"path", "data"}`;
  - `follow` (005): `{"post": <inputs поста>, "data": <inputs площадки> | null, "follow": {…}}` —
    то, что сейчас кладётся в `raw["follow"]` без `data`.
- У каждого коннектора — чистая `from_inputs(inputs) -> NormalizedVacancy | None`, повторяющая
  путь сбора: `parse_cards(card_html, fetched_at)` → `parse_detail(detail, fetched_at)` →
  `to_vacancy`. Сбор и `fetch_one` строят вакансию через неё же — одна дорога, разойтись нечему.
- `connectors/inputs.py` (новый): `reparse(inputs)` — по `parser` вызывает `from_inputs` нужного
  коннектора; `follow` — разбор поста и данных и склейка `apply_followed`.
- `apply_followed`, `not_followed`, `with_redirects`, `dump`/`load` — переезжают из
  `runs/follow.py` в `connectors/followed.py` (чистые; `runs` и `domain` импортируют оттуда).
- `TgPost.views` и `tg.views` убираются.

### Ревизии (§3.1–3.4)

`domain/revisions.py` (новый):

- `platform_data(item | vacancy) -> dict` — поля §3.1: `title`, `description_text` (для
  сравнения — со схлопнутыми пробелами, хранится как есть), `url`, `followed_url`,
  `published_at`, `is_archived`, `meta.<ключ>` с происхождением `platform`, `platform_skills`
  (отсортированный набор).
- `diff(old, new) -> dict[поле, {old, new}]`; `is_edit(changes)` — есть ключи кроме
  `is_archived`, `published_at`.
- `record(session, vacancy, item, inputs_row, run)` — по §3.5: дифф сохранённых данных и нового
  результата; пусто → ничего; иначе, если есть входные данные, — `reparse` старых
  (`fetched_at` — их момент) и дифф с новым результатом; непустой → строка `vacancy_revisions`.
  Ошибка повторного разбора — `log.warning`, ревизии нет. Затем `vacancy_inputs` перезаписывается.
- `record_closed(session, vacancy, run)` — ревизия `closed` (`is_archived` false → true), если
  вакансия не была архивной; входным данным ставится `gone_at`: повторный разбор таких входных
  данных даёт `is_archived = true` — иначе повторное открытие вакансии потеряется (старая страница
  показывала её открытой).
- `list_revisions(session, vacancy_id)`, `edited_at(session, vacancy_id)`.

`upsert_vacancy` получает `origin: RevisionOrigin(run_id, kind) | None` (`None` — без ревизий:
ручное создание) и вызывает `record` до перезаписи полей. `pipeline` (`collect`), `refresh`
(`refresh`), `by_link` (`by_link`) передают свой; пометка архивной в `refresh` и `by_link` —
через `record_closed`.

`vacancy_inputs.data` — `zlib` (уровень 6) от JSON, `bytea`.

### Окно правок веб-источников (§3.6)

- `WebSource.edit_window: Window = "3d"`, `recheck_interval: Duration = "1d"`. `Window` —
  длительность или `"0"` (выключено); `TelegramSource.edit_window` — тот же тип.
- `RunContext.visit(external_id, title, published_at) -> Visit`: `NEW` (неизвестна — открыть),
  `RECHECK` (известна, в окне, пора — открыть), `WINDOW` (известна, в окне, не пора — пропустить,
  но страница выдачи «живая»), `KNOWN` (известна вне окна, исключена или скрыта — пропустить).
  Пора — `vacancy_inputs.fetched_at` старше `recheck_interval` (или нет) либо заголовок карточки
  отличается от сохранённого `title`. Возраст — дата карточки, иначе `published_at`, иначе
  `first_seen_at`. Один запрос на карточку, как сейчас `is_known` (её заменяет).
- Цикл выдачи в семи веб-коннекторах: `ctx.known` → `ctx.visit`; страница без `NEW`/`RECHECK`/
  `WINDOW` — конец (сейчас — без новых). `max_items` считает и `RECHECK`.

### Статистика, фильтр, API

- `daily_stats`: `edited` — `count(distinct group_id)` по ревизиям `edited` за день.
- `FeedFilters.edited: bool` — `EXISTS` ревизии `edited` у любой вакансии позиции.
- `GET /api/vacancies/{id}/revisions`; в `VacancyDetail` — `revisions_count`, `edited_at`.

### БД — миграция 0029

- `vacancy_revisions` (§3.4) + индексы `(vacancy_id, changed_at DESC)`, частичный
  `(changed_at) WHERE edited`.
- `vacancy_inputs (vacancy_id PK FK CASCADE, fetched_at, gone_at, data bytea)`.
- Удаление `tg.views` из `source_metadata` и `metadata_origin`.

### Фронт

- `VacancyPage`: «изменена работодателем <дата>» в подзаголовке; панель «История на площадке»
  (`components/VacancyHistory.tsx`): `ItemAccordion`, таблица поле | было | стало, зарплата
  одной строкой (`format_salary` на фронте уже есть в карточке), описание — `diffLines`/`diffWords`.
- Фильтр: `edited` в `BOOL_KEYS`, бейдж, чекбокс в `FiltersPanel`.
- `StatsPage`: колонка «Изменено» с подсказкой.
- `SettingsForm`: «Окно правок» у всех источников, «Интервал перепроверки» у веб.

### `scripts/stand.py`

`up --inputs`; без него `pg_dump --exclude-table-data=vacancy_inputs`. `CLAUDE.md`, `README.md`.

## 2. Риски

- Семь копий цикла выдачи: правка в каждом коннекторе, тесты на фикстурах — на `visit`.
- `fetch_one` и сбор должны давать одинаковые данные из одних входов — иначе ручное «Обновить»
  даст ложную ревизию; поэтому оба идут через `from_inputs`.
- Перепроверка увеличит число открытых страниц: окно и интервал — настройки источника, `0`
  выключает.
- Живая проверка — на стенде (`--inputs`), миграция незамёрдженной ветки в dev-БД не попадает.

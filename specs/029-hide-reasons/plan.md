# 029 — План: причины скрытия и возврат при изменении условий

## 1. Модули

### Причины и значения работодателя (§2, §3.1)

`domain/hide_reasons.py` (новый):

- `REASONS: dict[str, Reason]` — ключ (`salary`, `experience`, `language`, `location`,
  `employment`, `stack`, `requirements`, `company`, `other`), подпись, отслеживаемые поля,
  функция «улучшения» (или `None` — любое изменение). Порядок — как в §3.1.
- `employer_metadata(item) -> dict` — значения работодателя у собранного/разобранного item:
  `build_source_metadata(item.metadata, extract_metadata(title + текст, ignore_usernames=[канал]))`
  + `apply_place(..., manual=None)`. Та же сборка, что в `upsert_vacancy`, но без ручных правок.
- `stored_employer_metadata(vacancy) -> dict` — для снимка: `source_metadata`, `place`
  пересчитан `apply_place(..., manual=None)` (в `source_metadata` он мог быть выведен из ручной
  локации).
- `field_value(metadata, field)` — сравнимое значение: `skills` → отсортированный набор имён
  (`key()` реестра); `work_format`, `place` → отсортированные списки; прочее — как есть.
- `watched(reasons, hiding) -> set[str]` — поля причин с режимом не `off`; `requirements` —
  псевдополе `description_text`.
- `improved(field, old, new) -> bool`:
  - зарплата — сравнение по полям `salary_*` целиком: та же `salary_currency` и
    `salary_period`, и выросли `salary_from` или `salary_to` (появление значения — рост);
    смена валюты или периода — улучшение не определено → считается изменением;
  - `experience_min` — уменьшился или исчез; `english_level` — ниже по `ENGLISH_LEVELS` или исчез;
  - `work_format` — появилась `remote`;
  - остальные — `True` (любое изменение).
- `snapshot(vacancies, reasons, hiding) -> dict` — `{vacancy_id: {поле: значение}}` по
  отслеживаемым полям (без `description_text`).

### Настройки (§5)

`config/models.py`:

- `HidingSettings`: `return_: Literal["off","any","better"] = "better"` (алиас `return`),
  `reasons: dict[ReasonKey, Literal[...]] = {}`; `mode_for(reason)`.
- `Settings.hiding: HidingSettings = HidingSettings()`.
- `TelegramSource.recheck_interval: Duration = "1d"` — для перепроверки скрытых (§4.4); у веб-
  источников поле уже есть (028).

### Скрытие (§3.2, §3.3)

`domain/groups.py`:

- `set_hidden(group, hidden, *, reasons=None, members=…)` — при скрытии: `hide_reasons` (если
  переданы), `hide_snapshot` по членам позиции, `returned_at`/`returned_changes` очищаются; при
  «Показать» — `hide_snapshot = None`, причины остаются.
- `set_reasons(session, vacancy, reasons, hiding)` — изменение причин скрытой позиции, снимок
  заново.
- `keep(session, group_id)` — «Оставить»: `returned_at = returned_changes = None`.
- Вакансия, попавшая в скрытую позицию (линковка, `position_sync`), получает строку в
  `hide_snapshot` — в `position_sync.apply` для групп, где у новой вакансии нет снимка.

`domain/vacancy_views.hide_matching(..., reasons)` — причины всем скрываемым.

### Возврат (§4.1–4.3)

`domain/hide_watch.py` (новый):

- `check(session, vacancy, revision, old_item, new_item, hiding) -> Returned | None`:
  1. `revision.edited` и позиция скрыта, у неё есть отслеживаемые поля — иначе `None`;
  2. `old = employer_metadata(old_item)`, `new = employer_metadata(new_item)` (оба — текущим
     кодом); «Требования» — `description_text in revision.changes`;
  3. поле изменилось: `old ≠ new` и `new ≠ снимок[vacancy_id]` (нет строки снимка — только первое);
     `better` → `improved()`;
  4. есть изменения → `hidden = False`, `hidden_at = None`, `hide_snapshot = None`,
     `returned_at = now`, `returned_changes = [{vacancy_id, revision_id, field, old, new, manual}]`
     (`manual` — значение из `manual_metadata`, если есть); `position_sync.touch_groups`.
- `revisions.record` отдаёт разобранный старый item: `_old_data` → `_old_item` (+ `item_data`
  снаружи), `record` возвращает `RevisionResult(revision, old_item)`.
- `upsert_vacancy(..., hiding: HidingSettings | None = None)` — после `record` вызывает `check`;
  `UpsertResult.returned: bool`. `pipeline`, `refresh`, `by_link` передают `settings.hiding`.

### Перепроверка скрытых (§4.4)

- `domain/hide_watch.due_hidden(session, source_id, now, max_age, interval, hiding, limit)` —
  вакансии источника в скрытых позициях с отслеживаемыми причинами (`hide_reasons && :watched`),
  не исключённые, `coalesce(published_at, first_seen_at) >= now - max_age`,
  `vacancy_inputs.fetched_at` нет или `<= now - interval`; архивные — тоже; порядок
  `fetched_at NULLS FIRST`; `limit`.
- `runs/pipeline._run_locked`: после обхода выдачи (и повторов ссылок), если прогон не `failed`, —
  `_recheck_hidden`: для каждой — `connector.fetch_one(one_vacancy_context(...), stored)` с паузой
  `request_delay` между открытиями; `None` → `revisions.record_closed` + `is_archived = True`
  (как `refresh`); иначе — upsert без фильтра ключевых слов (`revision=collect`). Ошибка одной —
  в лог, `item_errors`; `UnavailableError` (403 обычной страницей — вакансия скрыта на площадке) —
  как «пропала» (closed + архив), перепроверка продолжается; `BlockedError` (капча/антибот, `451`)
  прерывает перепроверку — прогон `partial`.
  Лимит — `max_items` источника, отдельно от лимита сбора. Кандидаты выбираются после обхода:
  обход скрытые не открывает (`visit` → `WINDOW`), а открытые им получают свежий `fetched_at`.
  Модуль — `runs/recheck.py`.
- `visit()` (028): скрытые в окне правок по-прежнему `WINDOW` — их открывает `_recheck_hidden`
  по своему интервалу; без отслеживаемых — не открываются нигде.
- Telegram: `fetch_one` читает пост по id; `recheck_interval` из TG-источника.

### Уведомление (§4.3)

- `RunResult.returned: int`; `_process_batch` и `_recheck_hidden` считают `UpsertResult.returned`.
- `notify/telegram_bot`: `should_notify` в режиме `changes` — `has_new or returned`;
  `format_message` — строка «↩️ Вернулись после скрытия: N» после автолинковки.

### Фильтры ленты (§6)

`domain/feed.FeedFilters`: `visibility: Literal["visible","hidden","all"] = "visible"` вместо
`show_hidden`, `returned: bool`, `notes: Literal["has","none"] | None`,
`hide_reasons: list[str]`. Условия:
- `visible` → `hidden IS FALSE`, `hidden` → `IS TRUE`, `all` — нет (исключение `linked=pending` —
  как сейчас);
- `notes`: `btrim(notes) <> ''` / `= ''`;
- `returned` → `returned_at IS NOT NULL`; `hide_reasons` → `hide_reasons && :reasons`.

`api/schemas/vacancies`: те же поля; `show_hidden: bool | None` остаётся на входе как устаревший
и превращается в `visibility="all"` (валидатор) — для старых сохранённых фильтров и ссылок.

### API (§8)

- `VacancyPatch.hide_reasons: list[ReasonKey] | None` — со `hidden=true` или у скрытой позиции —
  `set_reasons`.
- `BulkHideRequest.hide_reasons`.
- `POST /api/vacancies/{id}/keep` → `domain/groups.keep`.
- `VacancyDetail` и элементы ленты: `hide_reasons`, `returned_at`, `returned_changes`.
- Список причин с подписями — статический на фронте (`lib/hideReasons.ts`), как подписи значений
  полей: он нужен и в чистой `filterBadges`.

### Миграция 0030

`vacancy_groups`: `hide_reasons text[] NOT NULL DEFAULT '{}'`, `hide_snapshot jsonb`,
`returned_at timestamptz`, `returned_changes jsonb`; индекс `GIN (hide_reasons)` не нужен
(602 строки). Сохранённые фильтры — строка URL-запроса (`saved_filters.query`), их
`show_hidden` разбирает `lib/filters.ts` при чтении; миграция данных не нужна (на 2026-11-14 ни
в одном из 3 сохранённых фильтров `show_hidden` нет).

### Фронтенд

- `api/types`: поля §8, `HideReason`, `FeedFilters` (visibility, returned, notes, hide_reasons).
- `components/HideReasons.tsx` (новый): `Chip.Group` причин `size="xs"` + строка «Вернётся, если
  работодатель изменит: …» / «Не вернётся сама» (по настройке `hiding`).
- `HideModal`: чипы над «Заметками»; режим «Изменить причины» (без «Скрыть»).
- `FeedPage` («Скрыть отфильтрованные»): чипы в диалоге подтверждения.
- `VacancyCard`: у скрытой — бейджи причин; у вернувшейся — бейдж «Условия изменились» с
  подсказкой-списком и крестиком «Оставить».
- `VacancyPage`: причины в подзаголовке + «Изменить причины»; строка «Вернулась <дата>: …» над
  описанием со ссылкой на ревизию (`VacancyHistory`: якорь `revision-<id>`, раскрытие по якорю).
- Форматирование изменений — общий с `VacancyHistory` (зарплата одной строкой, подписи полей).
- `FiltersPanel`: «Видимость» (`SegmentedControl` xs) + «Вернулась»; «Заметки»
  (`SegmentedControl`); «Причины скрытия» (`MultiSelect`). `lib/filters.ts`: новые ключи,
  `show_hidden=true` в URL → `visibility=all`; `filterBadges` — бейджи §6.
- `DeleteVacancy`/`DontExclude` диалог: подсказка §7.
- `SettingsPage` («Основное»): панель «Скрытие» — `Select` режима по умолчанию и таблица причин
  с `Select` (наследует / off / any / better).
- Форма источника: «Интервал перепроверки» и у TG-источников (подсказка — только для скрытых).

### Документация

- 001: §5.4 — назначение удаления (§7); §8 — диалог «Скрыть» с причинами, фильтры §6;
  §6.1 — строка уведомления.
- README: возможности, статус 029.

## 2. Порядок

1. Миграция 0030 + модели, `HidingSettings`, `TelegramSource.recheck_interval`.
2. `hide_reasons.py` (чистые функции) + тесты.
3. Скрытие с причинами и снимком (`groups`, `hide_matching`, `position_sync`), API PATCH/bulk/keep.
4. `hide_watch.check` + правка `revisions.record`/`upsert_vacancy` + тесты (db).
5. Перепроверка скрытых в `pipeline` + тесты с фейковым коннектором.
6. Уведомление.
7. Фильтры ленты (backend).
8. Фронтенд: типы, причины, диалоги, карточка, страница, фильтры, настройки.
9. Документация, отметка 029 Implemented.
10. Живая проверка на стенде (`stand.py up -d -w --inputs`), `cleanup`.

После мержа (§10): разметка причин по заметкам на dev-БД.

## 3. Риски

- **Извлечение по старому тексту без входных данных.** Вакансии до 028 без `vacancy_inputs` —
  ревизий нет вообще (028 §3.5), значит, и возвратов: первая перепроверка лишь сохраняет входные
  данные. Возврат возможен со второй правки. Это следствие 028, принимаем.
- **Цена перепроверки** — до ~700 открытий в сутки при причинах у всех; лимит `max_items` на
  прогон и порядок «давно не открывавшиеся первыми» растягивают её по прогонам.
- **Браузер на каждую перепроверку** — `fetch_one` открывает свой контекст; для десятков
  вакансий за прогон приемлемо. Если станет медленно — общий контекст на пачку (отдельно).

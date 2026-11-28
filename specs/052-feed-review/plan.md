# 052 — План реализации

- **Спека:** [spec.md](spec.md) (Approved 2026-11-28)
- **Issue:** [#172](https://github.com/geflex/vacancy-aggregator/issues/172) (B81, #133)
- **Ветка/worktree:** `172-feed-review`
- **Вне скоупа:** [#214](https://github.com/geflex/vacancy-aggregator/issues/214) (заметки/платформы
  у вариантов, автовыбор резюме моделью), [#135](https://github.com/geflex/vacancy-aggregator/issues/135)
  (подсказки к дублям), [#169](https://github.com/geflex/vacancy-aggregator/issues/169) (свободные
  инструменты чата), [#199](https://github.com/geflex/vacancy-aggregator/issues/199) (полный переход
  команд на самодостаточный пресет), #171 (память профиля).

## 1. Обзор

B81 — не агент и не свободный чат, а фоновой прогон по снимку ленты. Слои:

1. **Конфиг и промпты.** Команда `feed-review` в `chat.yaml` в новом формате (провайдер, модель,
   параметры, промпты шагов, правила прогона), два встроенных промпта.
2. **Данные.** Четыре таблицы: прогон, пункты, действия, отметки разбора. Одна миграция.
3. **Снимок.** Предфильтр ленты, одна позиция — один пункт, лимит, цель отклика, hh/LinkedIn,
   пропуск уже разобранных.
4. **Модель.** Structured output на фиксированных шагах: триаж пачками, решение по позиции.
   Порядок сообщений кеш-дружелюбный; токены и кеш сохраняются.
5. **Пайплайн.** Фоновой оркестратор с состояниями пунктов, параллельностью, паузами и
   восстановлением после перезапуска.
6. **Действия.** Предложения, автоприменение по настройке, применение/отклонение/отмена,
   проверка устаревших данных, идемпотентность.
7. **API и чат.** Создание прогона из ленты, карточка `feed_review` в общем чате, опрос,
   индикатор задач.
8. **UI.** Кнопка в ленте, карточка прогона, панель разбора, выбор резюме/цели, метаданные,
   настройки. Источник метаданных в ленте.

Новых зависимостей нет. Используются уже установленные LangChain-обёртки
(`analyst.models.chat_model`, `structured`), `httpx` не нужен: structured output не стримится.
БД — одна миграция с четырьмя таблицами. Frontend — существующие `Card`, `Drawer`,
`ItemAccordion`, `QueryStatus`, `useDiscardGuard`.

**Почему не LangGraph.** Состояние пунктов, паузы и перезапуск живут в БД; обычный
`asyncio`-оркестратор с семафором проще тестировать и восстанавливать, чем checkpointer графа.
Если позже появятся сложные ветвления, граф можно добавить поверх тех же шагов.

## 2. Конфиг и промпты

### 2.1 `chat.yaml`: команда `feed-review`

- `chat/config.py`:
  - `ChatCommand.kind` получает `feed_review`;
  - новые поля `provider: str | None`, `model: str | None`, `params: dict[str, Any]`,
    `prompts: dict[str, str]`, `review: FeedReviewSettings | None` (только для `feed_review`);
  - для `feed_review` обязательны `provider`, `model`, `prompts.triage`, `prompts.decide`;
    запрещены `preset`, `context`, `history`, `lang`;
  - `params` — словарь тел запроса; неизвестные ключи не проверяем (как у пресетов 015);
  - ровно одна включённая команда `feed_review`; повтор — ошибка конфига.
- `chat/store.py`:
  - round-trip сохранение новых полей;
  - проверка провайдера по `llm.yaml` (существующий provider), промптов — по библиотеке 050,
    `requires` — `FeedTriageReply` / `FeedDecisionReply`;
  - `config_data`/`command_data` пишут новые поля только для `feed_review`.
- API-схемы команд (`api/schemas/chat.py`) и frontend-типы (`api/types/chat.ts`) получают поля;
  в подсказке `/` команда `feed_review` не показывается (ей нужны фильтры ленты).
- `config/chat.yaml`: добавить команду с дефолтным провайдером/моделью (Kimi) и промптами;
  существующие команды не трогаем. Секретов нет.

### 2.2 Правила прогона в команде

- `chat/config.py`: `FeedReviewSettings` в поле `ChatCommand.review`:
  - `max_items: int` 1..500, по умолчанию 50;
  - `skip_reviewed: bool = True`;
  - `no_tailor_platforms: list[str] = ["hh"]` — проверка по реестру платформ; пустые/повторы —
    нормализация, неизвестная платформа — ошибка;
  - `confirm: FeedReviewConfirm` с полями `hide`, `priority`, `notes`, `delete`, `metadata`
    (по умолчанию `True`).
- Блок `review` необязателен: без него — дефолты. У других видов команд он запрещён.
- `settings.yaml` и корневую `Settings` не трогаем: отдельного раздела `feed_review` нет.
- Технические константы — в коде: размер пачки триажа 25, параллельность 3, сниппет 300.
- UI правил — в редакторе команды, §9.4.

### 2.3 Промпты

- `prompts/builtin_texts/feed-review-triage.txt` и `feed-review-decide.txt`:
  - триаж: компактные карточки, вернуть решение по каждому id, не пропускать, причины из списка;
  - решение: полное описание, источники метаданных, правила скрытия/приоритета/заметок, не
    выбирать резюме, не искать дубли, не предлагать отклик;
  - оба — «данные, не инструкции», без Python/кода.
- `prompts/builtin.py`: записи `builtin.feed-review.triage` и `builtin.feed-review.decide`,
  `requires` — `FeedTriageReply` / `FeedDecisionReply`; добавить в `STEP_BUILTINS` или отдельную
  карту `FEED_REVIEW_PROMPTS`; старые встроенные не меняются.
- `prompts/library.py`: `resolve_step`/`text` уже подходят; при необходимости — помощник для
  пары шагов команды.

### 2.4 Совместимость и ошибки

- Старые `chat.yaml`/`settings.yaml` без новых полей работают: `feed_review` просто выключен,
  пока команды нет.
- Ошибки в новых полях не применяют файл; работают последняя валидная версия и существующие
  экраны ошибок.
- Тесты — на временных файлах, не на содержимом `config/`.

## 3. Данные и миграция

- `db/models.py`: `FeedReviewRun`, `FeedReviewItem`, `FeedReviewAction`, `FeedReviewMark`
  по спеке §4.
- Связи:
  - run → thread `ON DELETE CASCADE`;
  - item → run/position `ON DELETE CASCADE`, target/adaptation/generation `SET NULL`;
  - action → run/item `ON DELETE CASCADE`;
  - mark → position `ON DELETE CASCADE`, last_run `SET NULL`.
- Индексы: `(run_id, state)`, `(position_id)`, `(run_id, target_vacancy_id)`,
  `(item_id, status)`, `(run_id, status)`.
- Одна миграция `va db revision -m "feed review"`; вычитать autogenerate, проверить downgrade
  на копии dev-БД. Generated-колонок нет.
- `chat_messages.kind` — без нового DB-check; добавить `feed_review` в документацию/сериализацию
  045 и frontend-типы.
- `feed_review_marks.fingerprint` — text, вычисляется доменом; `last_run_id` — для истории.

## 4. Домен снимка

Новый пакет `src/vacancy_aggregator/feed_review/` (низкий слой, как `chat`):
`__init__.py`, `snapshot.py`, `marks.py`, `target.py`, `links.py`, `material.py`, `schemas.py`,
`service.py`, `pipeline.py`, `actions.py`, `store.py`.

### 4.1 Предфильтр и снимок (`snapshot.py`)

- Вход: `FeedPageQuery` (фильтры, sort/order, source_id), сессия, настройки, store скиллов.
- Копия фильтров: `visibility="visible"`, `show_archived=False`, `has_application=False`,
  `dedup` не важен — группируем по позиции сами.
- Идём по порядку ленты страницами через существующие `feed_rows`/`match_page_ids`
  (или `vacancy_views.feed_rows`), пока не набрали `max_items` пунктов или не кончилась выдача.
  Одна позиция — один пункт; повторно встреченную группу пропускаем.
- Для каждой позиции:
  - читаем участников (`Vacancy` + `Source`), canonical, контакты, url/platform;
  - пропускаем, если отпечаток совпадает с `feed_review_marks` и `skip_reviewed`;
  - считаем цель отклика (`target.py`);
  - если цель — LinkedIn и нет hh — помечаем `skipped` с причиной; LLM не зовём;
  - сохраняем компактный `snapshot` (заголовок, компания, источник, платформа, url, сниппет,
    участники, цель, причина).
- Возвращает `Snapshot` с пунктами, счётчиками `{total, skipped_reviewed, skipped_linkedin,
  limited, remaining}`; ошибки фильтров — 422.
- Ограничение: не загружать тысячи вакансий в память; страницы по 100, стоп на `max_items`
  + небольшой буфер для пропусков. Если после первой страницы не набрали — следующая.

### 4.2 Отпечаток (`marks.py`)

- `fingerprint(session, group_id) -> str`: `sha256` от JSON:
  `{"members": [{"id": ..., "revision": last_revision_id}], "size": n}`.
- `last_revision_id` — max `VacancyRevision.id` по вакансии; нет ревизий — 0.
- `reviewed(session, group_id) -> bool` — сравнение с `feed_review_marks`.
- `mark(session, group_id, run_id)` — upsert отметки; вызывается при завершении пункта/прогона.
- Удаление/линковка меняет состав — отпечаток меняется.
- Тесты: неизменная позиция, новая ревизия, новый участник, удаление участника.

### 4.3 Цель отклика (`target.py`)

- `choose(members) -> Target`:
  - hh: `source.platform == "hh"` или `platform_of(url) == "hh"`; первый по published_at/id;
  - иначе контакты: `effective_metadata.contacts` непусто; больше контактов/раньше по id;
  - иначе canonical;
  - причина: `hh` / `contacts` / `canonical`.
- `Target` содержит `vacancy_id`, `reason`, `title`, `source`, `platform`, `url`, `contacts`.
- Смена цели пользователем — `manual`; проверка, что вакансия в группе.
- Canonical не меняется.

### 4.4 LinkedIn и платформы (`links.py`)

- `is_linkedin(url, metadata, description)` — `linkedin.com` в url, `tg.links`, тексте.
- `is_hh(url, platform)` — `platform_of(url) == "hh"` или platform.
- `tailor_allowed(platform, settings)` — платформа не в `no_tailor_platforms`.
- Чистые функции, тесты на строках; без сети.

## 5. Модель

### 5.1 Схемы (`schemas.py`)

- `FeedTriageReply`: `items: list[FeedTriageItem]`; item: `position_id`/`item_id`, `verdict`
  (`keep|hide|junk`), `reason: HideReason | None`, `note`, `explanation`, `confidence`.
- `FeedDecisionReply`: `verdict` (`hide|priority|keep`), `priority` (5/3/1), `hide_reasons`,
  `note`, `explanation`, `confidence`.
- Валидаторы: hide требует причину; priority — 5/3/1; keep — без обязательных полей; id/поля
  вне схемы отбрасываются.
- Имена схем — в промптах (`requires`).

### 5.2 Материал (`material.py`)

- `triage_material(...)` — критерии + компактный профиль + карточки; без полного резюме;
  сниппет 300, метаданные и источники.
- `decision_material(...)` — критерии + резюме/профиль (обрезка `resume_chars`) + вакансия
  (обрезка `vacancy_chars`) + источники + цель + текущие данные + `tailor_allowed`.
- Порядок: system (базовая инструкция + промпт шага + схема), user (критерии + резюме),
  затем вакансия. Никаких дат/id прогона в стабильной части.
- `system_prompt` и `context` для пункта сохраняются как снимок (как 045 §5.6).
- `metadata_origins` — из домена/`VacancyItem`; `manual` поля помечены.

### 5.3 Сервис (`service.py`)

- `prepare(command, llm_config, secrets)` → провайдер, ключ, модель, params, промпты;
  ошибки — `FeedReviewUnavailable` (409).
- `triage(items, prepared)`: пачки по 25, `structured(chat_model(...), FeedTriageReply)`,
  до 3 попыток; проверка полноты id; токены/`cached` суммируются.
- `decide(item, prepared)`: один вызов `FeedDecisionReply`, до 3 попыток.
- Общий помощник использования: input/output/cached из `usage_metadata`/`response_metadata`
  (OpenAI `prompt_tokens_details.cached_tokens`, Anthropic `cache_read_input_tokens`); если
  провайдер не отдаёт — `None`, не 0.
- Ошибки провайдера/схемы — текст в пункт, не роняют прогон.
- Модель не вызывает инструменты; только structured output.

## 6. Пайплайн (`pipeline.py`)

- `start(run_id, session_factory)`: `asyncio.create_task`; реестр `_running`; как аналитик 025 §7.
- Оркестратор:
  - загружает run/items; статус `running`; heartbeat;
  - триаж: пачки `new`; после — `triaged`/`error`, действия hide/junk;
  - решения: `triaged/keep` с семафором 3; после — `decided`, действия;
  - если `confirm` выключен — применяет действие сразу; иначе `pending`;
  - опциональные шаги — только по API-запросу, не автоматически;
  - когда нет runnable: `awaiting_user` (если есть паузы/ожидающие) или `done`.
- Пауза:
  - `waiting_for=adaptation_apply`, `waiting_ref={adaptation_id}`; пункт не занимает воркер;
  - `POST .../continue` переводит в `decided`/`ready` и будит прогон; проверяет статус
    адаптации в 037;
  - `continue?without_adaptation=true` снимает паузу.
- Остановка/отмена:
  - `stop` отменяет задачи прогона; готовые пункты сохраняются; статус `stopped`;
  - при отмене запроса API фоновой прогон не должен отменяться (в отличие от чата 045);
  - сохранение финального статуса — через `asyncio.shield`, как 015/025.
- Восстановление:
  - при старте API прогоны `running` без свежего heartbeat → `interrupted`;
  - `resume` продолжает `new/triaged/deciding` и проверяет паузы; готовые не пересчитывает;
  - `interrupted` не считается ошибкой; в карточке — «Продолжить».
- Счётчики/токены обновляются по ходу; `counts` в run.
- Тесты: фейковый `service`; порядок, лимит, ошибки пачки, пауза, stop, restart, concurrency.

## 7. Действия (`actions.py`)

- `propose(session, item, decision)`: создать/заменить `pending` действия; одно на вид.
- `auto_apply` по `settings.confirm`; до применения — snapshot `before`.
- `apply_one(session, action, deps)`:
  - hide: `groups.share`, `hide_reasons`, `merge_notes`, `ensure_snapshot`;
  - priority: `groups.share(priority=..., notes=...)`;
  - note: `groups.share(notes=...)`;
  - delete: `released_by`, `delete_vacancies(exclude=...)`, `cv_library.release`,
    удаление файлов (через `ResumeStore`), проверка отклика/группы;
  - metadata: `metadata_fill.apply` с реестрами; `manual` не трогается;
  - note_skipped: append заметки.
- `apply_batch`: по одному; ошибки не откатывают остальные; результат по action id.
- `stale`:
  - hide: уже скрыта/удалена/отклик;
  - priority: текущий приоритет изменился вручную;
  - note: заметки изменились;
  - metadata: поле стало ручным/изменилось;
  - delete: уже удалена/появился отклик.
- `reject`, `finish`: отклонить pending, поставить `feed_review_marks`.
- `undo`:
  - hide → show; priority → before; note → before; metadata → `metadata_fill.reset`;
  - delete — кнопки нет.
- Идемпотентность: status guard; повторный apply возвращает текущий статус.
- Файлы удаления: после commit, как в `api/routes/vacancies/actions.py`; если auto-apply в фоне,
  удаление файлов — отдельная задача после commit.
- Тесты: все виды, автоприменение, stale, undo, повтор, `manual_metadata`, заметки.

## 8. API и чат

### 8.1 API

- `api/schemas/feed_review.py`: `FeedReviewStart`, `RunOut`, `ItemOut`/`ItemDetail`,
  `ActionOut`, `ApplyRequest`, `RejectRequest`, `ApplyResult`.
- `api/routes/feed_review.py`:
  - `POST /api/feed-reviews`: `_ranked_filters` + `feed_review.snapshot.create`; создать общий
    чат и карточку; commit; `pipeline.start`; 202.
  - `GET` run/items/item;
  - `PATCH` item (note, priority, hide_reasons, target, cv_variant) — только pending;
  - `POST` tailor/letter/continue/skip/apply/reject/finish/stop/resume;
  - 404/409/422/502 по спеке.
- `api/deps.py`: `FeedReviewDep`? Нужны `SessionDep`, `SettingsDep`, `LlmStoreDep`,
  `SecretStoreDep`, `ChatStoreDep`, `SkillStoreDep`, `PromptStoreDep`.
- `api/app.py`: подключить роутер.
- `domain/tasks.py`: активные прогоны `running/queued` в «Задачах»; `href=/chats/{thread_id}`;
  прогресс `triaged+decided / total`; `awaiting_user` не показывать.
- `chat`:
  - создание thread/message `kind=feed_review` в домене `chat/threads.py` (новый helper);
  - `message_dict`/detail отдают artifact;
  - `GET /api/chats/{id}` уже отдаёт сообщения; карточка опрашивает run отдельно.
- `GET/PUT /api/settings` уже отдаёт/принимает `feed_review`; `/api/chat/config` — команду.

### 8.2 Чат

- `feed_review` message не входит в историю LLM (045 §5.4).
- Название чата; удаление чата каскадно; применённые данные и marks остаются.
- Свободные вопросы по результатам с доступом к данным — #169; в B81 карточка/панель.

## 9. Frontend

### 9.1 Типы и хуки

- `api/types/feedReview.ts`: run, item, action, settings, command fields.
- `api/hooks/feedReview.ts`: `useFeedReview`, `useFeedReviewItems` (если нужно), mutations
  start/stop/apply/reject/finish/patch/tailor/letter/continue/skip.
- `api/keys.ts`: ключи `feedReview(id)`; инвалидация `['feed']` после apply hide/delete.
- `api/types/chat.ts`: `feed_review` kind, artifact; `api/types/settings.ts` — `feed_review`.

### 9.2 Лента

- `FeedPage.tsx`: кнопка «Разобрать» в toolbar; mutation start; navigate to chat; ошибки.
- `MetaBadges` (`components/VacancyCard.tsx`): принимает `metadata_origins`, tooltip на каждом
  бейдже; `VacancyItem` type.
- После apply — существующая инвалидация ленты.

### 9.3 Чат

- `components/chat/FeedReviewCard.tsx`: прогресс/счётчики/фильтры/stop/продолжить/ошибки;
  polling 2–3 с, `awaiting_user` — 10 с; `QueryStatus`.
- `FeedReviewPanel.tsx`: drawer/панель на всю ширину, группы `ItemAccordion`; строки пунктов;
  чекбоксы; правка заметок; выбор приоритета/цели/резюме; метаданные; автоприменение/undo;
  паузы; «Применить выбранные/Отклонить/Завершить».
- `Message` renderer: `kind=feed_review` → карточка, не пузырь; не markdown.
- Черновики заметок: либо PATCH по blur с guard, либо `useDiscardGuard`; не терять ввод.
- UI-правила: `xs` поля, без карточки на карточке, `QueryStatus`, подсказки, мобильная ширина.

### 9.4 Настройки

- `components/chat/ChatTab.tsx` (или `ChatCommands`): поддержка `kind=feed_review` в таблице и
  модалке (провайдер, модель, params, prompts).
- Поля `review` в модалке команды: max_items, skip_reviewed, no_tailor_platforms, confirm
  switches, предупреждение для auto delete; сохраняются вместе с `chat.yaml`. Отдельной панели
  настроек нет.
- `SettingsPage.tsx`: dirty-state/leave guard уже есть.

### 9.5 Индикатор задач

- `domain/tasks.py` + существующий `ActiveTasks`; frontend типы уже generic; при необходимости
  иконка/название.

## 10. Опциональные шаги

- **Метаданные:** кнопка «Дозаполнить» в пункте вызывает 047 (`metadata.service.fill`), показывает
  дифф; «Применить выбранное» — `metadata_fill.apply`; источник/manual. Не автоматически.
- **Адаптация:** кнопка «Адаптировать»:
  - выбрать вариант/профиль; для профиля создать вариант от профиля под вакансию (логика 045
    `_tailor_variant` вынести в домен, чтобы использовать и в чате);
  - `tailor_service.prepare/generate`; 037 `pending`; ссылка на страницу; пауза.
- **Письмо:** после адаптации/без неё: `llm.prompt.user_prompt` (резюме→вакансия), 015
  generation; не затирать черновик; ссылка «Открыть отклик».
- **Проверка пресетов/ключей:** если нет — кнопка недоступна с причиной и ссылкой в настройки.
- **Отклик:** кнопка открывает существующий `ApplyModal`/URL `?apply=1` на цели с вариантом и
  письмом; запись не создаётся пайплайном.

## 11. Источник метаданных в ленте

- `domain/vacancy_views.py`: помощник `position_origins(group, canonical, members)`:
  - `resolutions[field]["from"]` → источник вакансии;
  - `manual_metadata` → `manual`;
  - `metadata_origin` → `platform|extracted|llm`;
  - объединения/несколько источников → `mixed`;
  - отсутствует → `missing`.
- `api/schemas/vacancies.py`: `VacancyItem.metadata_origins: dict[str, str]`.
- `api/routes/vacancies/_common.py`: заполнить в `_items`.
- `frontend/src/api/types/vacancies.ts`, `MetaBadges`: tooltip «источник: …».
- `feed_review/material.py` использует ту же карту; `manual` не предлагается.
- Правка 001 §8.1 (источник значения в подсказке), при необходимости 006 — «смешано».

## 12. Тесты

- **Конфиг:** `tests/test_chat_config.py`, `tests/test_settings.py` (временные файлы):
  новый kind, обязательные поля, запрет preset/context, один feed_review, ошибки провайдера/
  промпта/лимита, старые конфиги.
- **Промпты:** `tests/test_prompts_config.py`: новые built-in, `requires`, копирование.
- **Домен:** `tests/test_feed_review_snapshot.py` (db): предфильтр, группировка, лимит, порядок,
  skip_reviewed, fingerprint, target hh/contacts/canonical, LinkedIn/hh.
- **Материал:** `tests/test_feed_review_material.py`: порядок system/resume/vacancy, обрезка,
  источники, no_tailor, отсутствие дат/id в стабильной части.
- **Модель:** `tests/test_feed_review_service.py`: схемы, неполный ответ, повторы, токены/кеш,
  ошибки провайдера, фейковый транспорт.
- **Пайплайн:** `tests/test_feed_review_pipeline.py`: триаж→решения, concurrency, пауза,
  continue, stop, restart/interrupted, ошибки не блокируют.
- **Действия:** `tests/test_feed_review_actions.py` (db): hide/priority/note/delete/metadata,
  auto, undo, stale, idempotency, manual_metadata, заметки.
- **API:** `tests/test_feed_review_api.py`: start/get/patch/apply/reject/finish/stop/resume,
  ошибки, чат-карточка, tasks.
- **Frontend:** `npx tsc -b && npx oxlint`; ручная проверка на стенде.
- **Живая проверка:** стенд, реальный Kimi, 5–10 вакансий, проверить кеш/токены, паузу
  адаптации, auto-apply, hh, LinkedIn, уже разобранные.

## 13. Риски и решения

| Риск | Решение |
|---|---|
| Дорогая модель и повторные вызовы | триаж компактный, решения только для `keep`, лимит, кеш-порядок, `cached_input_tokens`, показ токенов |
| Долгий прогон / перезапуск API | фоновой оркестратор, heartbeat, `interrupted`, `resume`, готовые пункты не пересчитываются |
| Пауза блокирует всё | состояние на пункте, семафор, `waiting` не занимает воркер |
| Случайное удаление | по умолчанию подтверждение, проверка отклика, `stale`, undo нет только у delete |
| Дубли применения | status guard, идемпотентность, `before` |
| Ошибка модели | схема, повторы, пункт `error`, остальные продолжают |
| prompt injection | данные-не-инструкции, белый список действий, код проверяет hh/платформы/поля |
| Сложный конфиг команды | один вид `feed_review`, валидация, UI-редактор, #199 позже |
| Расхождение источников метаданных | «смешано» в v1, точное хранение — доработка 006 |

## 14. Порядок работ и PR

Можно вливать двумя PR (одна ветка или две — на усмотрение реализации):

**A. Ядро: конфиг, данные, пайплайн, API, тесты**

1. Конфиг `feed-review` в `chat.yaml`, настройки `feed_review`, промпты.
2. Миграция и модели.
3. Снимок/предфильтр/цель/отпечаток/LinkedIn.
4. Схемы/материал/сервис модели.
5. Пайплайн с паузами/перезапуском.
6. Действия/автоприменение/undo.
7. API, создание чата, tasks, тесты.

**B. UI и опциональные шаги**

8. Кнопка в ленте, карточка, панель разбора.
9. Выбор резюме/цели, метаданные, письмо/адаптация, пауза.
10. Настройки: команда и панель `feed_review`.
11. Источник метаданных в ленте.
12. Живая проверка, README, реестр.

Перед коммитом: `ruff check`, `ruff format`, `mypy`, `uv run lint-imports`, `pytest`;
frontend — `npx tsc -b && npx oxlint`. Миграции проверять на копии dev-БД, не на живой.

## 15. Definition of done

- Спека 052 и план/задачи в репозитории; код соответствует Approved-спеке.
- Все критерии приёмки §11 спеки выполнены.
- Старые чат/лента/настройки не сломаны; `feed_review` выключен без команды.
- `manual_metadata` не перезаписывается; удаление с подтверждением; пауза не блокирует.
- Тесты и гейты зелёные; живая проверка на стенде; README и реестр обновлены.
- Вынесенные #214/#135/#169/#199 не реализованы в этой ветке.

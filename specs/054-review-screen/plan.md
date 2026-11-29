# 054 — План

- **Спека:** [spec.md](spec.md) (Approved 2026-11-29) · **Задачи:** [tasks.md](tasks.md)
- **Issue:** [#221](https://github.com/geflex/vacancy-aggregator/issues/221)
- **Макет:** [design/review/index.html](../../design/review/index.html)
- **Вне скоупа:** промпты (#221 §3), заметка в обычной ленте, передача резюме в диалог
  отклика, #199, #135, #214, #169.

## 1. Границы и слои

Правило 027: роуты не ходят в БД. Новые выборки, вычисление итога и вида решения — в
`src/vacancy_aggregator/feed_review/`; роуты только вызывают домен и собирают схемы. Фронт —
`frontend/src/pages/ReviewPage.tsx` + `components/review/`, типы — `api/types/review.ts`.

Схему БД не меняем: итог и вид решения вычисляемы, `counts` — jsonb. Единственная миграция —
**data-миграция** заметок (§5).

## 2. Backend

### 2.1 Домен: итог, вид решения, очередь

`feed_review/queue.py` (новый модуль):

- `outcome(item, actions) -> Literal[...]` и `decision_kind(item, actions)` — чистые функции,
  один источник правды для фильтра, фасетов и сортировки (тесты без БД).
- SQL-выражения для тех же значений (CASE по `state`, `decision->>'verdict'`,
  `triage->>'verdict'`, `payload->>'priority'`) — для `WHERE`/`ORDER BY` серверной очереди.
  Ранг: `delete 0, hide 1, none 2, low 3, medium 4, high 5`.
- `queue(session, *, status, decision, run_id, sort, order, limit, offset)`:
  - выбирает пункты всех прогонов, чьи чаты не удалены;
  - для «ожидает»/«пауза» следит, чтобы не было второго пункта по той же позиции
    (инвариант §3.2 обеспечивает предфильтр, но запрос берёт последний пункт на позицию);
  - витринные поля текущей позиции: мэтч (`vacancy_views.match` или домен мэтча), публикации,
    `group_size`, `compare_with`, `stage`, `is_new`, `hidden` — как в ленте;
  - действия — отдельным запросом по `item_id IN (...)`, без N+1;
  - фасеты (`status`, `decisions`, `runs`) — агрегатные запросы с теми же условиями, но без
    фильтра по измерению, для которого считается счётчик;
  - `total` и пагинация (50).
- Сортировка стабильная: после ключа — `feed_review_items.id` (иначе страницы «прыгают»).

`store.refresh_counts`:

- `decided` — `state in (decided, waiting, applied, skipped)`;
- `processed` — те же плюс `error`, **без** `triaged`/`deciding` (исправление 052 §10.2);
- старые прогоны без `decided` считаются на лету (fallback в API), миграция не нужна.

### 2.2 Предфильтр снимка

`snapshot.create` дополнительно пропускает позиции, у которых в **любом** прогоне есть пункт
с `pending`-действием или `state = waiting`:

- один запрос по `feed_review_actions` (`status = pending`) + `feed_review_items` (`waiting`)
  для пачки `group_ids` перед `targets.choose`/созданием пункта;
- счётчик пропущенных — в `Snapshot.skipped_pending` (для карточки: «пропущено: ждут
  подтверждения N»);
- тест: после `apply`/`reject` позиция снова попадает в снимок.

### 2.3 Заметка отдельным действием

- `pipeline._decide_item`: для `hide`/`priority` с непустой заметкой — `propose(hide|priority)`
  без `note` + `propose(note)`; для `keep` — только `note` (как сейчас).
- `actions.apply_one('hide'|'priority')` не пишет `notes`; `apply_one('note')` — `groups.share`
  с `merge_notes`; `before` — прежние заметки.
- `PATCH` (`api/routes/review.py`): `note` правит `pending` `note`-действие, создаёт его при
  отсутствии; `priority`/`hide_reasons` — как 052 §5.
- `actions.apply_many`/`reject_many(session, action_ids)`: группируют по `run_id`, вызывают
  существующие `apply_batch`/`reject`; возвращают результат по каждому действию.
- `reject` для пункта без действий: клиент зовёт `skip` (эндпоинт прогона), а массовый
  «Отклонить отфильтрованные» — отклоняет действия и скипает пункты без действий.

### 2.4 API

`api/schemas/review.py`:

- `ReviewItemOut` — поля пункта + `outcome`, `decision_kind`, `run` (`id`, `title`),
  `actions` (переиспользовать `FeedReviewActionOut`), витрина;
- `ReviewFacets` — `status`, `decisions`, `runs`, `total`;
- `ReviewListOut` — `items`, `facets`, `total`.

`api/routes/review.py`:

| Метод | Путь | Реализация |
|---|---|---|
| GET | `/api/reviews` | `queue()`; валидация `sort/order/status/decision` |
| PATCH | `/api/reviews/items/{id}` | правка действия заметки/приоритета/причин/цели/резюме |
| POST | `/api/reviews/apply` | `apply_many` + `_delete_files` для удалённых + `refresh_counts` |
| POST | `/api/reviews/reject` | `reject_many` + скип пустых + `refresh_counts` |

- Схемы ответа не отдают секреты и `system_prompt` (детали — по существующему
  `/api/feed-reviews/{id}/items/{item_id}`).
- Существующие роуты 052 не меняются, кроме правок §2.2/§2.3 и удаления панели во фронте.

### 2.5 Схема ответа без объяснения

`feed_review/schemas.py`: убрать `explanation` из `FeedTriageItem`/`FeedDecisionReply`.
Pydantic игнорирует лишние поля, поэтому старые промпты продолжают работать; тексты промптов
правятся отдельной задачей (#221 §3). Сохранённые `triage`/`decision` с `explanation` читаются,
но API/UI их не показывают.

## 3. Frontend

### 3.1 Типы и хуки

- `api/types/review.ts`: `ReviewItem`, `ReviewFacets`, `ReviewList`, `ReviewOutcome`,
  `ReviewDecisionKind`; экспорт в `api/types/index.ts`.
- `api/hooks/review.ts`:
  - `useReviewQueue(params)` — `useInfiniteQuery` (50 на страницу), ключ включает фильтры;
  - `useReviewPendingCount()` — лёгкий запрос `limit=1` для счётчика в навигации
    (refetch 60 с, и после мутаций);
  - `useReviewPatch`, `useReviewApply`, `useReviewReject` — инвалидируют очередь, счётчик,
    `['feed']`, `['vacancy']`, задачи.
- `api/types.ts` — синхронизировать вручную с `api/schemas/review.py`.

### 3.2 Страница и компоненты

- `pages/ReviewPage.tsx`: `useSearchParams` для `status/decision/run/sort/order/prio`
  (значения по умолчанию не пишутся в URL), шапка с массовыми кнопками, панель фильтров,
  сводка, бесконечный список (как в `FeedPage`), пустое состояние.
- `components/review/ReviewCard.tsx`: карточка по макету; переиспользует `MatchBadge`,
  `GroupBadge`, `MetaBadges`, `ORIGIN_LABELS`, `publicationRange`, `formatSalary`,
  `formatPlaces`; заметка — `Text` + значок `Tooltip`; действия — `Group`/`Checkbox`;
  «Подробнее» — существующие поля цели/резюме/кнопок.
- `components/review/ReviewFilters.tsx`: `SegmentedControl`, `Select` с счётчиками, переключатель
  приоритета, селект сортировки, кнопка порядка.
- `components/review/ProgressStrip.tsx`: полоса и текст этапов.
- Цвета галочек — `lib/reviewColors.ts`: `DECISION_COLORS`, `CHIP_COLORS`, `checkboxProps(kind)`
  (Mantine `color` + `styles` для «высокого» — фон `red.4`, рамка `red.7`, галочка `red.0`/тема).
  В тёмной теме — свои значения через CSS-переменные темы.
- `VacancyCard.tsx`: вынести `ORIGIN_LABELS` (или взять из `lib/meta`) без изменения поведения.

### 3.3 Навигация и чат

- `Layout.tsx`: пункт «Разбор» (`/review`), иконка, счётчик `useReviewPendingCount`.
- `main.tsx`: маршрут `/review`.
- `FeedReviewCard.tsx`:
  - «Открыть разбор» → `/review?run={id}`, «Показать в ленте» → `/` с фильтрами прогона
    (исправить `/feed` → 404);
  - убрать `FeedReviewPanel`, оставить прогресс/stop/resume/finish и ссылки.
- Удалить `FeedReviewPanel.tsx` и неиспользуемые хуки после переноса; проверить, что
  детали пункта (tailor/letter/metadata) доступны на экране.

### 3.4 Цвета

- `lib/applications.ts`: `priorityColor(1) → 'blue'` (5 red, 3 yellow, 2 orange).
- Проверить, где ещё используется цвет приоритета (бейджи ленты, доска откликов, карточка
  вакансии) — визуально и в тестах цвета нет.

## 4. Тесты и проверки

- Backend:
  - `tests/test_feed_review_queue.py` — итог/вид решения, фасеты, фильтры, сортировка и
    ранг, пагинация, витринные поля, один пункт на позицию.
  - `tests/test_feed_review.py` — предфильтр снимка с pending/waiting, note-действие,
    apply/reject через прогоны, миграция заметок.
  - API-тесты: `/api/reviews` (фильтры/схема), PATCH, apply/reject, 409/422.
  - Гейты: `uv run ruff check .`, `ruff format`, `mypy`, `lint-imports`, `pytest`.
- Frontend: `npx tsc -b`, `npx oxlint`; живая проверка на стенде (`scripts/stand.py up`)
  с прогоном на копии dev-БД и `--inputs` (нужны пункты/история).
- Миграция: прогнать на копии dev-БД (`DATABASE_URL` + `va db current`), проверить
  upgrade/downgrade и повторный запуск.

## 5. Миграция заметок

`va db revision -m "feed review note actions"` (data):

1. Для каждого `feed_review_actions` с `status = 'pending'`, `kind in ('hide','priority')`,
   `payload->>'note' <> ''` и без существующего `pending` `note` на том же `item_id`:
   - вставить `note` с `payload = {"note": …}`, `before = {"notes": <из before исходного>}`,
     `run_id`, `item_id`, `auto = false`;
   - убрать `note` из payload исходного действия.
2. `downgrade`: вернуть заметку в `hide`/`priority`, удалить созданные `note`-действия
   (только помеченные миграцией? — проще: только `pending note`, у которых есть парный
   `pending hide/priority`; описано в миграции).
3. Миграция идемпотентна при повторном запуске (проверка отсутствия парного note).

## 6. Риски

- **Фасеты дорогие** на сотнях пунктов: агрегатные запросы с индексами `(run_id, state)`,
  `(item_id, status)`; лимит 50 на страницу; кэш React Query.
- **Расхождение Python- и SQL-логики** итога/ранга: один набор тестов-таблиц на оба
  представления; SQL CASE держим рядом с функциями в `queue.py`.
- **Сортировка по jsonb** может не использовать индекс: очередь ограничена прогонами
  пользователя (сотни), приемлемо; при росте — материализованный ранг (отдельная задача).
- **Правило «одно неподтверждённое решение»** останавливает повторный разбор позиции, пока
  пользователь не решил: это осознанно (иначе очередь дублируется); на экране есть
  «Отклонить/Пропустить».
- **Миграция заметок**: только `pending`; применённые/отклонённые не трогаем; даунгрейд
  описательный, данные применённых действий не восстанавливаются.
- **Удаление панели** ломает старые ссылки/закладки на чат: карточка остаётся, ведёт на экран.
- **Права/один пользователь**: без изменений (052 §9).

## 7. Порядок работ

1. Домен: итог/вид, очередь и фасеты, счётчики, предфильтр, note-действие, миграция.
2. API: схемы, роуты, массовые действия, тесты.
3. Фронт: типы/хуки, страница, карточка, фильтры, прогресс, навигация, палитра, чат-карточка.
4. Удаление панели и чистка хуков.
5. Схема без `explanation`; промпты — отдельно.
6. Цвет приоритета; README, реестр, история 052, стенд, тесты.

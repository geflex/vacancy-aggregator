# 014 — План

## 1. Настройки и история (backend)

- `config/models.py`: `timezone: str` (проверка через `zoneinfo.ZoneInfo`, по умолчанию
  `Europe/Moscow`), `applications: ApplicationSettings` (`deadline_days ≥ 1` = 7,
  `deadline_warn_days ≥ 0` = 1, `daily_goal ≥ 0` = 0); `Settings.zone` → `ZoneInfo`.
- `config/settings.yaml`: блок `applications` и `timezone: Europe/Minsk`.
- Таблица `setting_history` (`key`, `day`, `value`; PK `(key, day)`), миграция `0013`.
- `domain/stats.py`:
  - `record_history(session, settings, today)` — upsert `(key, today)`, если значение отличается
    от последней записи; первая запись — с `date.min`. Вызывается при старте API (lifespan),
    после `PUT /settings` и `/settings/raw` и в начале запросов статистики и `expired_on`
    (так ловится правка файла руками; `ConfigStore` перечитывает файл по mtime).
  - `value_on(history, day)` и `last_day(published, history)` — чистые функции (§5.1 спеки):
    по отрезкам истории `[s_i, s_{i+1})` со значением `w_i` кандидат `max(P, s_i, P + w_i)`,
    первый, что меньше `s_{i+1}`.
  - `expired_positions(session, settings, start, end)` → `{день: {group_id}}`: вакансии видимых
    позиций, не в архиве, с днём публикации ≥ `start − max(w) − 1` (более ранние на результат не
    влияют — последний день ≤ P + max(w)); последний день позиции — максимум по вакансиям; отклик
    позиции с днём ≤ D исключает её из дня D.
  - `daily_stats(session, settings, start, end)` → строки `{day, new, applications, goal,
    expired}`; `new` и `applications` — `GROUP BY` по дню `timezone(tz, …)` в SQL.
- Сегодня — `datetime.now(zone).date()`; функции принимают `today` для тестов.

## 2. API

- `routes/stats.py`: `GET /stats/today` → `{day, applications, goal, expiring, deadline_days,
  deadline_warn_days, timezone}` (политика срока заодно — фронту не нужно грузить весь
  `/settings` для карточки и шапки); `GET /stats/daily?start=&end=` (по умолчанию 30 дней по
  сегодня).
- `FeedQuery.expired_on: date | None`; в маршруте ленты позиции дня D → `FeedFilters.group_ids`
  (`Vacancy.group_id IN (…)`; пустой набор — пустая лента).
- Срок у вакансии в ответе API не добавляется: фронт считает его из `published_at` /
  `first_seen_at`, `hidden`, `stage` и политики из `/stats/today` (правка §6 спеки).

## 3. Frontend

- `lib/deadline.ts`: последний день и статус (`ok` / `warn` / `today` / `overdue`) по политике,
  дни — в `timezone` (dayjs `utc` + `timezone`).
- `useToday()` — `/stats/today`, `refetchInterval` 60 с; инвалидация после мутаций отклика и
  сохранения настроек. `useDailyStats(start, end)`.
- Шапка (`Layout`): `DailyProgress` перед кнопками — `RingProgress` + `3 / 5`, ссылка на `/stats`.
- Сайдбар: «Статистика» (`/stats`); `pages/StatsPage.tsx` — выбор периода, таблица, итоги;
  «истекло» — ссылка `/?expired_on=D&published_from=all`.
- Лента: бейдж срока в `VacancyCard`; период по умолчанию — `deadline_days` (вместо `max_age`,
  и у ленты источника). Карточка вакансии — строка «Откликнуться до».
- `FiltersPanel`: «Истекли в день» (`DateInput`), `expired_on` в `lib/filters.ts`
  (считается в «Фильтры (N)»).
- `SettingsForm`: блок «Отклики» — три числа и часовой пояс.

## 4. Тесты

- Чистые: `last_day` (без истории, увеличение, уменьшение, несколько смен), `value_on`.
- `db`: `record_history` (без изменений — нет записи; изменение — запись сегодняшним днём; два
  изменения за день — одна запись); `daily_stats` (новых по группам, отклики по дням в `timezone`,
  истекло с группой из двух вакансий и откликом, скрытые/архивные не считаются, цель по истории);
  API `/stats/*`, `expired_on` в ленте, `PUT /settings` пишет историю.

## 5. Риски

- Пересчёт «истекло» при каждом запросе — на тысячах вакансий за период дёшево; если станет
  медленно — кэш по прошедшим дням.
- Часовой пояс браузера и `timezone` могут различаться — фронт считает дни в `timezone`.

# 023 — План: добавление вакансии по ссылке

## 1. Модули

### `runs/by_link.py` (новый)

- `LinkRef` — распознанная ссылка: `kind` (`page` | `telegram`), `platform`, `key`
  (`external_id` вакансии `manual`), `url` (каноническая), для Telegram — `chat_url`
  (`t.me/<chat>`) и `message_id`.
- `parse_link(url) -> LinkRef | None` — чистая: `vacancy_ref` по всем платформам (включая
  `telegraph`), затем пост Telegram (`telegram_links.parse_post_link`). Редирект площадки —
  `is_redirect`, раскрывается `follow.location` (async-обёртка `resolve_link`).
- `page_keys(platform, url, raw, followed_url) -> set[str]` — ключи страницы вакансии для §3.1:
  ключ собственной ссылки (по платформе источника) + `raw.follow.target`, если данные взяты по
  ссылке; у вакансии `manual` — её `external_id` + `raw.follow.target`.
- `find_existing(session, ref)` — вакансия той же страницы (§3): источник платформы с тем же
  `external_id`; TG-источник с тем же постом (по `lower(url)` = каноническая ссылка поста);
  `manual` с тем же `external_id`.
- `link_same_page(session, vacancy_id)` — после создания вакансии: найти вакансии с общим ключом
  страницы (для собранной — только `manual` по ссылке; для `manual` — собранные) и связать
  `groups.link(..., manual=False)` подтверждённо; пропуск — отклонённая пара (`LinkRejection`),
  два отклика в группах. Вызывается в `upsert_vacancy` при создании **до** `auto_link`; если
  связали — автолинковка не нужна.
- `fetch_by_link(run, settings, env, ...)` — загрузка: страница — `connector.fetch_one` с
  контекстом выбранного источника (§4.1, `settings_context`); пост — `TelegramConnector.fetch_one`
  с TG-источником (url заменён на ссылку чата), затем `Follower.find/follow` по всем платформам
  и `telegraph`. Возвращает `NormalizedVacancy` с `external_id = key`, `url`, `followed_url`,
  `raw.by_link = {link, settings_source}`.
- `add_by_link(run_id, ...)` — исполнение прогона: существующая → `vacancy_id` без загрузки;
  иначе загрузка, `upsert_vacancy(manual, …, dedup)`, `run.vacancy_id`, `created = 1`.
  Ошибка — `failed`, вакансия не создаётся; ошибка перехода из поста — `partial`.

### Прогоны

- Миграция 0024: `runs.link TEXT`, `runs.link_source TEXT` (источник настроек загрузки).
- «Прогон одной вакансии» = `vacancy_id IS NOT NULL OR link IS NOT NULL` (`Run.one_vacancy`):
  очередь, планировщик, список прогонов источника, прерванные прогоны.
- `refresh_vacancy`: прогон с `link` или вакансия `manual` с `raw.by_link` → `by_link`;
  `enqueue_refresh` разрешает такие `manual`. Пропала со страницы — архивная.

### API

- `GET /api/vacancies/by-link/check?url=` → `LinkCheck {kind, platform, label, url,
  sources: [{id, name}], default_source, existing}`; нераспознанная — `kind = null`.
- `POST /api/vacancies/by-link {url, settings_source?}` → `{run, existing}`; 422.
- `VacancyDetail.added_by_link: bool` — показывать «Обновить с площадки».

### Фронтенд

- `CreateVacancyModal`: поле ссылки + проверка (debounce) + выбор настроек + «Загрузить»;
  опрос прогона (как `RefreshButton`), тосты по завершении, если окно закрыто.
- `VacancyPage`: `RefreshButton` и для `added_by_link`.

## 2. Риски

- Сессия Telegram: прогон добавления читает пост тем же клиентом, что и прогоны TG (как
  «Обновить с площадки» TG-вакансии сейчас) — отдельной блокировки не добавляем.
- Профиль браузера площадки — общий; одновременность уже решает `browser_context`.
- `vacancy_ref` у коннекторов должен давать тот же id, что `external_id` собранной вакансии —
  так уже полагается 005.

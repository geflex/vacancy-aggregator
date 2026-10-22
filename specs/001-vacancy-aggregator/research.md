# 001 — Разведка источников

Дата: 2026-10-23. Проверка с немецкого IP, обычными HTTP-запросами (curl), без авторизации.

## Сводка

| Источник | Технически | Официальный доступ | Условия использования |
|---|---|---|---|
| hh.ru | API `/vacancies` → 403 без токена; сайт → 451 с не-RU IP | API-ключи только работодателям/рекрутинговым сервисам после модерации | не проверялись |
| talanto.work | Открытый JSON `GET /api/jobs/?q=…` (+ `/api/jobs/{id}`, `/api/jobs/facets`) — 200, без авторизации | Эндпоинты перечислены в их `llms.txt` как «Public API endpoints useful for retrieval» | `/terms` запрещает «Mass or automated data collection (scraping, parsing)… bots, scripts»; `robots.txt` — `Disallow: /api/` |
| hirify.me | Nuxt SSR: `/?search=…` и `/jobs/{id}-{slug}` отдают готовый HTML; внутренний `/api/*` закрыт | Официальный REST API / MCP / CLI в подписке **Hirify Plus**, с дневными лимитами | ToS §3.2: запрещено ходить во внутренний API и автоматизировать в обход официального доступа; запрещено собирать каталог «чтобы построить на нём другой продукт: … базу данных, бота, рассылку или агрегатор». Личный поиск работы через официальный доступ разрешён |
| rvc.global | Next.js SSR на `app.rvc.global/jobs`; публичного REST/GraphQL нет | Read-only MCP `https://app.rvc.global/mcp` — только «тизеры» (≤10 результатов, без полного описания, контактов и ссылки на отклик); для работы агентом нужен RVC Pro ($5/мес) | `llms.txt`: «Do not use RVC as a generic scrape… or a public jobs API»; обход HTML-страниц ради собственного индекса — «not an allowed integration» |

## Детали

### hh.ru
- `GET https://api.hh.ru/vacancies?text=python` → `403 {"errors":[{"type":"forbidden"}]}`.
- `GET https://api.hh.ru/areas` → 200 (справочники открыты).
- `https://hh.ru/` → 451 с IP в DE.

### talanto.work
- Next.js (RSC), карточки вакансий есть в SSR-HTML, поиск `/?q=python`.
- `GET /api/jobs/?q=python` → `{items[20], total, limit, offset, facets, facet_stats}`.
  Поля элемента: `id, title, company, location, remote_type, level, employment_type,
  salary_min/max, salary_currency, salary_min_usd/max_usd, published_at, skills, is_premium,
  is_locked, …`.
- Часть вакансий `is_premium: true, is_locked: true` — скорее всего, без подписки полные данные
  недоступны.
- Пагинация `limit`/`offset`. Фасеты: `employment_type, job_source, level, region, remote_type,
  salary_currency, skills, vacancy_lang`.

### hirify.me
- Nuxt SSR, `/?search=python` отдаёт карточки (`a.vacancy-card-link` → `/jobs/{id}-{slug}`).
- `robots.txt`: `Disallow: /api/*`, `/?search*`, `/?page*`.
- `llms.txt` отсылает к официальному доступу: `https://hirify.me/mcp-api` (Hirify Plus).

### rvc.global
- `rvc.global` → редирект на `https://app.rvc.global/jobs`, Next.js.
- `robots.txt`: `Disallow: /api/`.
- MCP-инструменты: `rvc_search_jobs` (role_text, target_country_codes, work_arrangements,
  posted_within_days, salary, seniority, limit ≤ 10), `get_job(id)`.

## Вывод по Playwright

С технической стороны Playwright не нужен ни для одного из трёх сайтов: все отдают данные в SSR-HTML
или JSON без JS-челленджей. Он может понадобиться для hh.ru, если там включится антибот-защита
(сейчас проверить нельзя из-за 451). Ограничения здесь не технические, а в условиях использования
площадок — см. сводку.

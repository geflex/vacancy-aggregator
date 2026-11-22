# 035 — План

## 1. hh (B101)

- `connectors/hh.py`:
  - `parse_salary`: разбор без «от/до», диапазонов через `–`/`—`/`-`; точная сумма → `from = to`.
  - `parse_detail`: новые блоки `vacancy-header-schedule` / `vacancy-header-terms`; разбор
    занятости, опыта, форматов, оформления, графика и часов; старые `data-qa` — запасной путь.
  - `MAX_PAGES` и докстринг: 20 карточек на страницу.
- `tests/fixtures/hh/`: новые снимки текущей вёрстки (выдача + 4 страницы вакансий), старые
  оставить.
- `tests/test_hh.py`: новые проверки полей и зарплат; прежние проверки на старых снимках
  сохраняются.
- `tests/test_inputs.py`: новые hh-снимки проходят повторный разбор.
- Проверить `va fetch` hh на живом сайте (или стенде) до и после правки.

## 2. HireHi (B95)

- `connectors/hirehi.py`:
  - `BASE`, `SERVICE_PARAMS = ("page",)`, `MAX_PAGES`;
  - `Card`, `parse_cards` (id, заголовок, дата, путь), `vacancy_ref`, `search_url`;
  - `parse_detail` (JSON-LD + видимые свойства + навыки + хлебные крошки), `to_vacancy`,
    `from_inputs`;
  - `HirehiConnector.fetch` (каталог, пагинация «Вперёд», остановка по `max_age`/известным),
    `fetch_one`, открытие вакансии Ctrl+кликом в новой вкладке.
- `connectors/registry.py`: платформа `hirehi`.
- `config/models.py`: `HirehiSource`, `PLATFORMS`, `FollowPlatform`.
- `config/settings.yaml`: включённый источник `hirehi` с `profession: python`.
- Frontend: `PLATFORM_LABELS`, подсказка в `CreateVacancyModal`, `MULTI_VALUE_HELP`,
  список `follow_links` в `SettingsForm`.
- `tests/fixtures/hirehi/`: выдача (`list.html`), несколько вакансий (`detail-*.html`), 404
  (если получится снять).
- `tests/test_hirehi.py`, `tests/test_inputs.py`: разбор и повторный разбор.
- `tests/test_config.py`: набор платформ, разбор параметров, `search_urls` HireHi.
- `README.md`: площадка в списке, структура коннекторов.

## 3. Проверки

- `uv run ruff check .`, `uv run ruff format .`, `uv run mypy`, `uv run lint-imports`.
- `uv run pytest tests/test_hh.py tests/test_hirehi.py tests/test_inputs.py tests/test_config.py`.
- Полный `uv run pytest`.
- Frontend: `npx tsc -b && npx oxlint`.
- Живой прогон HireHi и hh на стенде (`scripts/stand.py up -d -w`) или `va fetch --record`.

## 4. Риски

- HireHi может включить DDoS-Guard на отдельные запросы: тогда браузер с постоянным профилем
  обязателен, разбор остаётся на снимках.
- Ссылки пагинации HireHi рендерятся сервером; клик по «Вперёд» — без конструирования URL
  следующих страниц (003 §4).
- Новые блоки hh могут отличаться у части вакансий (скрытые поля, другой порядок пунктов):
  разбор по пунктам, а не по позициям.
- Старые фикстуры hh должны продолжать разбираться запасным путём, иначе сломаются тесты
  028/023.

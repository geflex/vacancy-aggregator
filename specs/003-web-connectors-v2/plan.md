# 003 — План

- **Статус:** Approved (2026-10-27) · **Спека:** [spec.md](spec.md)

## 1. Этап A — пресеты (на текущих коннекторах)

- `config/models.py`: общий `WebSource(SourceBase)` с `params: WebParams` и
  `param_presets: list[WebParams]`; `search_params()` → список словарей (пресет поверх `params`,
  `None` отброшены; пустой список пресетов → `[params]`). `HhParams` без `mode`.
- Ключ пресета для курсоров — канонический query-string (сортированные ключи): курсор не теряется
  при перестановке пресетов. Для `--record` — номер пресета (`list-p0-…`).
- Каждый коннектор: чистая функция `search_url(params, page)`; цикл по `search_params()` вместо
  `ctx.keywords`; `ctx.keywords` в коннекторах не используется. Курсор hirify — по ключу пресета.
- `matching/keywords.py`: пустой список ключевых слов = совпадение для всех.
- `GET /api/sources` → `search_urls: [{label, url}]` (label — поля пресета); `connectors/registry.py`
  отдаёт `search_url` без запуска браузера. Ссылки на странице «Источники».
- `config/settings.yaml`: `text`/`q`/`search` у hh/talanto/hirify (замена глобальных keywords).

## 2. Этап B — браузер v2 (`connectors/browser.py`)

- Постоянный профиль: `launch_persistent_context(VA_DATA_DIR/browser/<platform>)`, файловая
  блокировка профиля (`fcntl`) — прогоны платформы ждут друг друга (воркер, CLI).
- Не headless: в docker воркер запускается под `xvfb-run` (Xvfb в образе); локально без `DISPLAY` —
  headless как запасной вариант с предупреждением в логе.
- Маскировка: разведка `patchright` (drop-in замена Playwright с закрытыми утечками CDP/webdriver)
  против ручных init-скриптов; выбор фиксируется здесь после проверки на тестовых страницах
  (`bot.sannysoft.com`, `browserscan`). Стабильные viewport/локаль/таймзона/UA = реальные версии.
- `block_resources` — по умолчанию `false` для веб-площадок; при `true` блокируется только аналитика.
- Хелперы «как пользователь» (`connectors/human.py`): `open_start(url)` — единственный `goto`;
  `click(locator)` — прокрутка к элементу, движение мыши по траектории, клик со смещением;
  `scroll_feed()`; `read_pause(text_len)`; `next_page()` — пагинация → «Показать ещё» → прокрутка.
  Все навигации main-frame логируются; в live-тестах проверяется, что `goto` был один на пресет.
- `Recorder` сохраняет `page.content()` (снимок DOM) — фикстуры тестов.
- Капча/блок → `BlockedError` с текстом спеки §3.

## 3. Этап C — площадки (по одной, порядок: rvc → hirify → talanto → hh)

Для каждой: разведка в видимом браузере (выдача, пагинация, открытие вакансии, где данные в DOM,
JSON-LD), запись снимков `--record`, чистые функции `parse_list_dom(html)` / `parse_detail_dom(html)`
на selectolax с селекторами в одном месте модуля, навигация хелперами, тесты на снимках, живой
прогон. talanto — сначала причина пропуска вакансии из спеки §5.

## 4. Риски

- Вёрстка меняется чаще встроенного JSON → селекторы по семантике (роли, `data-*`, тексты кнопок),
  ошибка «0 карточек» с понятным текстом.
- Медленнее (паузы чтения, клики) — приемлемо при текущих объёмах.

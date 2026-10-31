# 012 — План

- **Статус:** Approved (2026-10-31) · **Спека:** [spec.md](spec.md)

## 1. Общий слой

- `config/models.py`: `HabrSource`, `GeekjobSource`, `GetmatchSource` (`WebSource`), платформы
  в `SourceConfig`, `PLATFORMS`, `FollowPlatform`.
- `connectors/registry.py`: три записи в `_CONNECTORS` (ленивый импорт); `parse_search_url`,
  `search_urls`, `vacancy_ref`, `platform_of` работают через модуль площадки без изменений.
- `connectors/pagedata.py` — общие чистые функции новых коннекторов: `job_posting(tree)` (первый
  JSON-LD `JobPosting`), `ld_date(value)` (дата/время JSON-LD; без зоны — Москва),
  `ru_date(text, now)` («30 октября», «29 апреля 2022», «30 октября 2026 г.» → полночь МСК),
  `ld_salary(posting)` и `ld_employment(posting)` → нормализованные поля.
- Фронт: `PLATFORM_LABELS`, `MULTI_VALUE_HELP` (все три — ключ повторяется в URL), список
  `follow_links`.
- Спеки 001 (§2, §3.2) и 005 (§2–§3): упоминание новых платформ.

## 2. Площадки

Каждая — модуль `connectors/<platform>.py` по образцу talanto/hh: `BASE`, `SERVICE_PARAMS`,
селекторы в начале модуля, `search_url(params)`, `vacancy_ref(url)`, `parse_cards(html)`,
`parse_detail(html)`, `to_vacancy(...)`, класс коннектора с `fetch` / `fetch_one` / `_open` /
`_next_page`. Курсор — `old` (вакансии старше `max_age`, чтобы не открывать снова).

- **habr:** `search_url` добавляет `sort=date` (и `type=all`, если не задан). Карточка несёт
  `time[datetime]` → вакансия старше `since` на карточке останавливает пресет без открытия
  (выдача отсортирована). Открытие — клик по заголовку, ожидание URL вакансии, «Назад».
  Архив — HTTP 410 при `fetch_one` → `is_archived`.
- **geekjob:** без `qs` — `/vacancies`; дата карточки → остановка как у habr. С `qs` —
  `sort=1`, без остановки по дате (старое пропускается и запоминается), «Показать ещё» —
  если кнопка видима. Вакансия — новая вкладка (`expect_page`), читается и закрывается.
  Разбор вакансии — внутри `header`/основного блока (не блок «Ещё интересные вакансии»).
- **getmatch:** выдача не отсортирована (003 §2): листание до страницы без новых карточек или
  `MAX_PAGES`; служебные `p`, `s`. Карточки — только `.b-vacancy-card` с заголовком-ссылкой,
  повторы по id. Вакансия — новая вкладка. Дата — JSON-LD `datePosted`. Архив — баннер
  «Вакансия в архиве» / нет `JobPosting` → `is_archived`.

## 3. Тесты

- Фикстуры `tests/fixtures/{habr,geekjob,getmatch}/` — снимки разведки, пропущенные через
  `strip_page` (как `--record`).
- `tests/test_<platform>.py`: карточки, вакансия → `NormalizedVacancy`, `search_url`,
  `vacancy_ref`, `parse_search_url` (служебные отброшены), архив.
- `test_pagedata.py`: русские даты, даты JSON-LD.
- Живая проверка: `va fetch <id>` с временным конфигом по каждой площадке.

## 4. Риски

- getmatch и поиск geekjob рисуются JS — селекторы по классам BEM/CSS-модулей
  (`[class*=Pagination-module]`) хрупкие; ошибка «0 карточек» с понятным текстом.
- Дата getmatch из JSON-LD без зоны — считаем МСК.

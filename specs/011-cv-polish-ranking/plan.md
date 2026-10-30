# 011 — План

Спека: [spec.md](spec.md).

## 1. Кэш PDF (`cv/cache.py`)

- `PdfCache(dir, limit=100)`: ключ — `sha256(BUILD_VERSION + engine + source)`; файл
  `<ключ>.pdf`; попадание обновляет `mtime` (LRU по времени использования); после записи —
  удаление самых старых сверх лимита. Запись атомарная (временный файл + `rename`).
- `get_or_build(engine, source, build)` — одновременные запросы одного ключа ждут одну сборку
  (`asyncio.Lock` на ключ, в процессе).
- `domain.cv.build` берёт PDF через кэш; кэш — синглтон на `VA_DATA_DIR/cv-cache` (как
  `get_renderer()`), в тестах подменяется.
- Заголовок ответа `X-Cv-Cache: hit|miss` — для отладки.

## 2. Ранжирование (`cv/match.py`, чистые функции)

- `profile_experience(profile, registry, today) -> dict[key, years]` — из `my_skills`.
- `variant_experience(profile, resolution, registry, today)` — стеки `resolution.cv.companies`
  (уже с правками варианта) с периодами этих компаний; основные навыки варианта — по стекам или
  весь стаж включённых компаний; `extra_skills` — 0.
- `match(skills, mine, registry) -> Match | None` — §6.2 спеки: канонизация реестром,
  «не навыки» отброшены, повторы — один раз; `Match{score, missing, short}`.
- Лента (`domain/feed.py`): `sort="match"` — выборка `(id, merged.skills, ключ даты)` по
  фильтрам, оценка в Python, сортировка `(есть оценка, оценка, дата, id)` по убыванию,
  курсор — смещение (как у `relevance`), затем загрузка страницы по id в этом порядке.
- `GET /api/vacancies`: `sort` по умолчанию `match`, `rank_by`; `VacancyItem.match` считается
  для каждой вакансии страницы при любой сортировке. Пустые «мои навыки» → `published`.

## 3. Фронтенд

- `@dnd-kit/sortable` (+ `@dnd-kit/utilities`): общий компонент `SortableSkills` — строка
  навыков через запятую, перетаскивание с мышью и клавиатурой, необязательные `×` и «+ навык».
- Вариант: «Порядок в группах» на `SortableSkills`. Профиль: «Справочники» — один столбец,
  `SortableSkills`, «+ навык»/`×` через `PUT /api/skills/{name}` (категории навыка).
- `Collapsible`-строка компании (Профиль → Опыт, вариант → Опыт), «Развернуть/Свернуть все».
- Доска: высота `calc(100dvh - …)`, у колонки свой `ScrollArea`, заголовок вне него.
- Лента: сортировка `match` по умолчанию, `rank_by` в URL и селект вариантов; значок оценки
  с подсказкой в `VacancyCard`; `published_from` по умолчанию из `max_age` настроек (источника),
  очистка — `published_from=all` в URL.

## 4. Риски

- Сортировка по совпадению читает навыки всех отфильтрованных вакансий: при тысячах — десятки
  мс; период по умолчанию (§6.5) сужает выборку.

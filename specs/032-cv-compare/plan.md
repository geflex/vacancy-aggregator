# 032 — План: сравнение вариантов резюме

Основа: [spec.md](spec.md). Новых таблиц и миграций нет.

## 1. Backend

### 1.1 Сравнение резюме (`cv/compare.py`)

Чистые функции, без БД:

- `resume_diff(old: ResolvedCv, new: ResolvedCv) -> Divergence` — расширение отчёта о расхождении
  (017 §7) для двух вариантов:
  - переиспользовать `_companies`, `_records` из `cv/divergence.py`;
  - у компании сравнить ещё `page_break`; добавить отчёт о **порядке** компаний и достижений
    компании (последовательность общих id) — как `Change(kind="changed")`;
  - вёрстка — `Change` в разделе «Вёрстка»: `template`, `markdown_template`, `text_template`,
    `justify`, `date_format`, `filename`, `max_pages`, `section_breaks`, `group_by_project`;
  - язык — `Change` в разделе «Резюме»;
  - `skills_added` / `skills_removed` — как теперь;
  - ошибки/осиротевшие — не в отчёте, а у сторон (§3.2 спеки).
- `unordered` right/left naming: «добавлено» = есть справа.

### 1.2 Правки с происхождением (`cv/edits.py`)

- `EditItem` (pydantic): `section`, `kind`, `element` (label), `ref` (устойчивый ключ места+вида),
  `before`, `after` — значения для показа «было → стало»; `value` — нормализованное значение для
  сравнения «общее у обеих сторон» (не отдаётся в API).
- `details(overrides, profile) -> list[EditItem]` — тот же обход, что `summarize` (009 §4.5),
  но с элементами. Названия элементов — из профиля (компания, достижение, проект, навык,
  группа, язык, контакт, настройка вёрстки); у переопределения удалённого элемента —
  «осиротевшая правка» с id.
- `effective(overrides, profile, own) -> list[EditItem]`:
  - `all = details(merged, profile)`;
  - `own_refs` — `ref` из `details(own, profile)`;
  - у каждой правки `origin = own if ref in own_refs else inherited`;
  - `before` — из `details(inherited, profile)` с тем же `ref`, иначе значение по умолчанию
    профиля (текст, должность, порядок, уровень языка, псевдоним) — best effort.
- `summarize` не меняется: бейдж 009 §4.5 остаётся прежним.
- `shared` — по паре `(ref, value)` двух сторон (совпадает место, вид и значение).

### 1.3 Упорядоченные списки (`cv/compare.py`)

- `ordered_lists(left: ResolvedCv, right: ResolvedCv, registry) -> list[OrderedList]`:
  - компании — `id`, текст: название / должность / даты;
  - у компании: стек (ключ — канонический навык, текст — псевдоним стороны) и достижения
    (`id`, текст);
  - группы навыков (`category`, название) и их навыки (ключ — канонический из `names`,
    текст — показанное название).
- Модели: `ListItem(key, text, changed, before, after)`, `ListRow(key, left, right)`,
  `OrderedList(key, label, order_changed, rows, left, right)`; у строки компании — вложенные
  `OrderedList` (стек, достижения), у строки группы — навыки.
- `changed` — значения стороны различаются (текст/должность/даты; для навыка — имя).
- `order_changed` — относительный порядок **общих** ключей различается.
- `rows` — выравнивание по §3.4: строки по левому порядку; общий элемент — одна строка;
  правые элементы без пары вставляются после своего предыдущего элемента.
- `left` / `right` — порядки сторон для режима «как есть» и линий.
- `RCompany` получает `stack_names: list[str]` (канонические, параллельно `stack`) — для
  сопоставления навыков при псевдонимах; заполняется в резолвере, рендереры не меняются.

### 1.4 Текстовый diff

- Нейтральный: `render(cv, await template_for(session, "builtin:text", "text"))` для обеих сторон.
- Шаблонами сторон: `template_for(session, cv.layout.text_template, "text")` для каждой стороны.
- `text_diff` и `text_diff_own` в ответе (spec §4); diff — `cv.divergence.text_diff`.

### 1.5 API

- `domain/cv/compare.py`: `async compare(session, left_id, right_id | None, registry)`:
  - левый — вариант (404), правый — вариант (404) или `None` = основа левого;
  - `Bases` даёт `base`; у основы: профиль, `layers[:-1]`, название и ссылки;
  - разрешение `/api/cv/compare?left=&right=` (правая — id или `base`), 422 при `left == right`;
  - собирает стороны (правки, ошибки, предупреждения, осиротевшие), отчёт, списки, тексты.
- Схемы в `api/schemas/cv.py`; роут — `api/routes/cv/compare.py`, подключается в
  `routes/cv/__init__.py` **до** `variants.router`? Путь `/cv/compare` не пересекается с
  `/cv/{variant_id}` (FastAPI различает), но включаем рядом с library.
- Роут не ходит в БД сам (027): только домен.

## 2. Frontend

- Типы — `api/types/cvCompare.ts`; хуки — `useCvCompare(left, right)` в `api/hooks/cv.ts`
  (ключ `cvKeys.compare`).
- Роут `/cv/compare` в `main.tsx` (до `/cv/:id`).
- `pages/CvComparePage.tsx`:
  - вкладки в адресе (`tab=summary|side|edits`);
  - выбор сторон: `Select` слева (варианты), `Select` справа («Основа» + варианты, кроме левого);
  - в шапке — язык, «правок: N», ссылка «Открыть»;
  - `QueryStatus` на загрузке; пустые состояния.
- `components/cv/compare/`:
  - `SideBySide.tsx` — две колонки, режимы «как есть» (линии SVG) и «выровнено» (общие строки);
    один переключатель на вкладку; hover подсвечивает пару; `ResizeObserver` перерисовывает
    линии; горизонтальная прокрутка при нехватке ширины;
  - `EditsCompare.tsx` — разделы аккордеоном, свои/унаследованные, пометка «общее»,
    «Только различия»;
  - отчёт — существующий `DivergenceReport` + свёрнутый `text_diff` (два варианта diff).
- Точки входа: пункт «Сравнить» в меню строки библиотеки (`Rows.tsx`) и кнопка в шапке
  редактора варианта (`CvVariantPage.tsx`).
- Вкладка «Рядом» по умолчанию раскрывает разделы с различиями.

## 3. Тесты

- `tests/test_cv_compare.py` — чистые функции:
  - `resume_diff`: компании/достижения/порядок/вёрстка/язык/навыки;
  - `details`/`effective`: свои vs унаследованные, общие, `before`;
  - `ordered_lists`: выравнивание, `order_changed`, вложенные списки, псевдонимы навыков.
- `tests/test_cv_compare_db.py` (маркер `db`): эндпоинт — две стороны, основа, 404, 422,
  `text_diff` / `text_diff_own`.
- Обновить тесты резолвера, если меняется `RCompany` (добавочное поле).

## 4. Порядок работ

1. `RCompany.stack_names` + тесты.
2. `cv/edits.py`: `details`, `effective`.
3. `cv/compare.py`: `resume_diff`, `ordered_lists`.
4. Домен `compare`, схема, роут.
5. Тесты backend.
6. Типы/хуки, страница, компоненты, точки входа.
7. `README.md` — раздел «Резюме»: экран сравнения; при необходимости `specs/README.md`.
8. Проверки: `ruff check`, `ruff format`, `mypy`, `pytest`, `npx tsc -b`, `npx oxlint`.

## 5. Риски

- **Линии-связки**: позиции строк меняются при раскрытии/прокрутке — мерить после рендера,
  `ResizeObserver` на контейнер; вложенные списки — свой SVG на каждый список.
- **Объём страницы «Рядом»**: длинные резюме — разделы свёрнуты, кроме различий; `Table`-подобная
  горизонтальная прокрутка.
- **Правки без эффекта**: `clean_overrides` хранит no-op значения; в сравнении они считаются
  правками, но «общие» по значению — согласовано со сводкой 009 §4.5.
- **Псевдонимы навыков**: без `stack_names` одинаковый навык под разными именами не сопоставится.
- **Шаблон текста удалён**: `template_for` откатывается на встроенный — diff не падает.
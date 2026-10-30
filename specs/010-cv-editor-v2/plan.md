# 010 — План

Спека: [spec.md](spec.md).

## 1. Модель (`cv/model.py`)

- `LevelInfo.grade: Text` (по умолчанию `Junior`/`Middle`/`Senior`/`Lead` на обоих языках;
  старые документы без `grade` получают значение по умолчанию).
- `Achievement.project: str | None` — id проекта той же компании; несуществующий проект при
  разрешении считается «без проекта» (UI снимает привязку при удалении проекта).
- `Profile.core_skills: list[str]`; `Overrides.core_skills: dict[str, bool]`.
- `Layout.template: str | None` — id шаблона (`builtin:latex`, `builtin:html`, `<число>`).

## 2. Разрешение (`cv/resolve.py`)

- Подстановки текстов — `{years}`, `{grade}`; имени файла — `{name}`, `{title}`, `{grade}`,
  `{lang}`; `DEFAULT_FILENAME = "{name}_{grade}_Python"`.
- Отбор достижений: проект исключён вручную (`projects.<id>.include = false`) → `auto = false`
  у его достижений; ручное `include` сильнее. Переключатель `show_projects` на достижения не
  влияет.
- `RItem` достижения получает `project`; `RCompany.groups: [{project, achievements}]` (включённые
  проекты) и `RCompany.ungrouped` (без проекта / проект не показан).
- `ResolvedCv`: `grade`, `core_skills`; `RLayout.template`, `RLayout.page_breaks` не нужен —
  разрывы компаний остаются в `RCompany.page_break`.

## 3. Навыки (`cv/skills.py`)

- `my_skills`: `core: bool`; основной навык без стеков — опыт = весь стаж.
- `vacancy_skills`: статус `core` — основной навык варианта, не показанный в резюме.

## 4. Рендер (`cv/render.py`, `cv/latex.py`)

- `Template(id, name, engine, body, builtin)`; встроенные — файлы пакета
  `cv/templates/cv.html`, `cv/templates/cv.tex`.
- Jinja `SandboxedEnvironment`, `StrictUndefined`. HTML — автоэкранирование HTML. LaTeX —
  разделители `<< >>`, `<% %>`, `<# #>`, финализатор `tex_escape` для всех выражений, `raw` —
  маркер без экранирования (`Markup`-подобный класс `TexRaw`).
- Иконки (`cv/icons.py`): иконки `editor_py` — PNG, обведённые potrace, и `tg.svg` — SVG-пути
  в своих рамках с размером/сдвигом оригинала (одни для обоих движков); в HTML — `<svg>`,
  в LaTeX — TikZ `svg.path`
  (`\cvicon{<path>}`), в контексте — `icons[kind]` готовым фрагментом.
- `TemplateError(message, line)` — синтаксис/рендер Jinja.
- `cv/latex.py`: `lualatex -interaction=nonstopmode -halt-on-error -no-shell-escape` во временном
  каталоге, таймаут 60 с, `asyncio.Lock`; нет `lualatex` — `LatexError("LuaLaTeX не установлен")`;
  ошибка — `LatexError` с хвостом лога (строки от `!`). Шрифт: `Tinos`, иначе `Liberation Serif`
  (`\IfFontExistsTF`).
- `build(cv, template) -> Built(engine, source, pdf)`: HTML → Playwright, LaTeX → lualatex.
- Встроенный LaTeX-шаблон: microtype (expansion + protrusion), `\tolerance=1000`,
  `\emergencystretch=3em`, Lua `post_linebreak_filter` «строка с `glue_set` > `\cvraggedratio`
  — по левому краю»; компания — `minipage[t]`. В HTML — `.company { break-inside: avoid }`.

## 5. БД (миграция 0012)

- `cv_templates(id bigserial, name text, engine text check in ('latex','html'), body text,
  updated_at timestamptz)`.
- `applications.resume_source_name/type/path` — nullable.

## 6. Domain / API

- `domain/cv.py`: CRUD шаблонов; `template_for(variant)` (неизвестный id → встроенный того же
  движка, иначе `builtin:latex`); удаление шаблона переписывает `layout.template` в собственных
  переопределениях вариантов на встроенный того же движка. Экспорт/импорт — с `templates`,
  при импорте id своих шаблонов в переопределениях перенумеровываются.
- `api/routes/cv.py`: `/templates` (+ `check`), `/variants/{id}/source`, `preview` по движку,
  `pdf` через `build`. Ошибки шаблона/сборки — 422 `{message, errors, log?, line?}`.
- Отклик: снимок сохраняет PDF и исходник (`ResumeStore.save_bytes`), удаление — оба файла;
  `GET /vacancies/{id}/application/resume-source`; `ApplicationOut.resume.source`.

## 7. Docker

- Слой с TeX (`texlive-xetex texlive-latex-recommended texlive-latex-extra texlive-pictures
  texlive-fonts-recommended fonts-croscore`) — сразу после базового образа, до копирования
  `pyproject.toml`/`uv.lock` и кода: правки кода и зависимостей его не пересобирают.

## 8. UI

- Типы API, хуки шаблонов.
- `/cv/templates`: список, редактор (моноширинный `Textarea` с номерами строк), «Проверить»,
  Ctrl+S, предпросмотр выбранного варианта, справка по контексту.
- Вариант: «Шаблон» в «Вёрстке», «Разрыв страницы перед» (`MultiSelect` компаний и разделов),
  «Скачать исходник», предпросмотр — iframe по URL (HTML или PDF), основные навыки (+/−).
- Профиль: `zoom` ~1.12 на странице; у достижения — выбор проекта; грейд в уровнях;
  основные навыки в «Справочниках»; заголовки категорий жирные, сетка 2 столбца.
- `BiText`: иконка Яндекс Переводчика у каждого поля; подсказка подстановок.
- «Навыки вакансии»: статус `core`. Отклик: скачать исходник.

## 9. Риски

- Встроенный LaTeX-шаблон должен совпасть с `editor_py` визуально — сверка вручную по PDF.
- Сборка LaTeX ~1–3 с: предпросмотр LaTeX обновляется с задержкой (debounce в UI).

# 009 — План

Спека: [spec.md](spec.md).

## 1. Категории в реестре (правка 007 §2.1)

- `skills/registry.py`: `Category(name, en)`, `SkillEntry.categories: tuple[str, ...]`,
  `Registry.categories`; `parse_registry` — справочник `categories`, ссылки навыков на
  неизвестные категории и дубли категорий — ошибки. `Registry.version` категории **не**
  включает: правка категорий не запускает переизвлечение.
- `skills/store.py`: `_edit` меняет весь документ; `set_categories(categories, renames)` —
  справочник целиком (порядок, `en`), переименование/удаление обновляет `categories` навыков.
- API: `SkillIn/SkillOut.categories`, `GET/PUT /skills/categories` (`{categories, renames,
  version}`); переименование навыка (`PUT /skills/{name}` с другим `name`) переименовывает
  ссылки резюме (§3, `cv.refs.rename_skill`).
- UI: категории — чипы в таблице, фильтр, мультиселект в диалоге навыка, диалог «Категории»
  (добавить, переименовать, удалить, порядок, английское название).

## 2. Модель (`cv/model.py`, pydantic)

- `Text {ru, en}` (оба `str | None`). Уровни `junior < middle < senior < lead`.
- **Профиль** — один JSON-документ: `name`, `location`, `contacts[{id, kind, label, url}]`,
  `locations[{id, name}]`, `levels{level: {position, title}}` (названия по умолчанию),
  `about`, `about_by_level{level: Text}`, `labels{key: Text}` (подписи разделов, ключи
  фиксированы, значения по умолчанию в коде), `companies[...]`, `education[...]`,
  `languages[...]`, `skill_order[str]`, `hidden_skills[str]`.
  - Компания: `id, name, location, start "YYYY-MM", end "YYYY-MM" | null, positions[{level,
    title: Text | null}], stack[str], projects[{id, text}], achievements[{id, text, levels[],
    skills[]}]`.
  - Образование `{id, name, qualification, location, start: int | null, end: int}`;
    язык `{id, name, level}`.
  - id элементов — короткие случайные строки, их выдаёт фронт (стабильны, на них ссылаются
    варианты).
- **Переопределения варианта** — частичный документ, все поля необязательны; «множества» —
  словари `{ключ: bool}`, чтобы наследник мог как добавить, так и снять:
  `lang, level, title, about, show_projects, company_order[id], companies{id: {include,
  position, page_break, projects{id: {include}}, achievements{id: {include, text}},
  achievement_order[id], stack{skill: bool}}}, excluded_skills{skill: bool},
  hidden_skills{skill: bool}, extra_skills{skill: bool}, skill_order{category: [skill]},
  education{id: {include}}, languages{id: {include, level}}, contacts{id: {include}},
  layout{justify, date_format, filename, max_pages, section_breaks{section: bool}}`.
- **Наследование** — глубокое слияние словарей по цепочке «корень → вариант» (ребёнок
  выигрывает; списки и скаляры заменяются целиком). «Вернуть к основе» — удалить путь из
  своих переопределений. «Расплющить» при удалении родителя — `merge(родитель, ребёнок)`
  становится переопределениями ребёнка. «Отвязать» — `merge(цепочка)` и `parent = null`.

## 3. Разрешение (`cv/resolve.py`, чистые функции)

`resolve(profile, overrides, registry, today) -> ResolvedCv` + `issues[{severity, ref, message}]`
(`ref` — путь элемента: `companies.<id>.achievements.<id>`, для перехода в редакторе):

- язык/уровень (по умолчанию `ru` / `senior`), тексты — `t(Text)`: нет перевода у включённого
  элемента — ошибка; подстановка `{years}` (`years_of_experience`: объединение месячных
  интервалов компаний, до `today` для «по настоящее время»), `{{`/`}}`.
- компании: порядок `company_order`, остальные — по `start` убыв.; стек = профиль + `stack`
  варианта − исключённые; должность — ручная или максимальная `≤ level` (нет — ошибка);
  проекты — если `show_projects` и не исключены; достижения — автоотбор (уровни; не все
  технологии исключены) поверх ручных `include`, порядок `achievement_order`, текст —
  переопределение; технология включённого достижения не в стеке — ошибка.
- навыки: объединение стеков включённых компаний + `extra_skills` (предупреждение у каждого)
  − скрытые (профиль ⊕ вариант) − исключённые; группы — категории реестра по порядку;
  внутри — `skill_order[категория]` варианта, затем `skill_order` профиля, затем по алфавиту;
  навык без категории — не показывается; навык не из реестра — предупреждение.
- ссылки переопределений на несуществующие элементы профиля — ошибки «осиротевшее».
- пустые компании/разделы — предупреждения.
- `cv/skills.py`: `my_skills(profile, today)` (§8 спеки), `vacancy_skills(resolved, profile,
  overrides, vacancy_skills, registry)` — статусы панели §4.4.
- `cv/refs.py`: `rename_skill(doc, old, new)` по профилю и переопределениям, `orphans`.

## 4. Рендер (`cv/render.py`)

- Jinja2-шаблон `cv/templates/cv.html` + CSS (A4, поля как у LaTeX-преамбулы, шрифт —
  Times-подобный `Liberation Serif`/`Times New Roman`), иконки контактов — встроенные SVG.
  Предпросмотр — тот же HTML с `@media screen`: лист A4 по центру, места разрывов страниц
  отмечены.
- PDF — `cv/pdf.py`: общий headless Chromium (patchright), запускается лениво, один на процесс,
  `asyncio.Lock`; `page.set_content` → `page.pdf(format="A4", print_background=True)`; число
  страниц — по объектам `/Type /Page` (для `max_pages`). Ошибки разрешения — PDF не строится
  (422 со списком).
- Имя файла — шаблон `layout.filename` (`{name}`, `{title}`, `{lang}`), по умолчанию
  `{name}_{title}.pdf` с транслитерацией и `_` вместо пробелов.

## 5. БД — миграция 0011

- `cv_profile(id smallint pk check id = 1, document jsonb, version int, updated_at)`.
- `cv_variants(id, name, parent_id → cv_variants ON DELETE RESTRICT, vacancy_id → vacancies
  ON DELETE SET NULL, overrides jsonb, created_at, updated_at)`.
- `applications.cv_variant_id → cv_variants ON DELETE SET NULL`.
- Пустой профиль создаётся при первом чтении (не миграцией): личных данных в репозитории нет.

## 6. Домен и API (`domain/cv.py`, `api/routes/cv.py`)

- Профиль: `GET/PUT /cv/profile` (`{document, version}`, 409 при чужой версии).
- Варианты: `GET /cv/variants` (список с `parent_id`, `vacancy`, ошибки/предупреждения,
  `has_extra_skills`), `POST` (`{name, parent_id, vacancy_id, overrides}`), `GET/PATCH/DELETE
  /cv/variants/{id}` (PATCH: `name`, `parent_id` (проверка циклов), `vacancy_id`, `overrides`
  целиком; `detach: true`), DELETE — расплющивает наследников.
- `GET /cv/variants/{id}/resolved` — `{resolved, issues, inherited (слитые переопределения
  родителя), own}`; `/preview` (HTML), `/pdf`, `/vacancy-skills`.
- `GET /cv/skills`; `GET /cv/export`, `POST /cv/import` (заменяет профиль и варианты,
  `parent_id` переназначаются, несуществующие вакансии — `null`).
- Отклик: `POST /vacancies/{id}/application` — `cv_variant_id` (Form) вместо файла: PDF
  варианта сохраняется `ResumeStore.save_bytes`; `ApplicationOut.cv_variant {id, name}`.
- Вакансия: `VacancyDetail.cv_variants [{id, name}]` — для ссылки из карточки.

## 7. UI

- Навигация: «Резюме» (`/cv`). Страницы:
  - `CvListPage` — дерево вариантов (язык, уровень, вакансия, значки ошибок и «навыки без
    опыта»), «Новый вариант», «Профиль», экспорт/импорт.
  - `CvProfilePage` (`/cv/profile`) — вкладки «Шапка», «Опыт», «Образование и языки»,
    «Справочники»; черновик в состоянии, «Сохранить»/«Отменить» (как настройки), 409 —
    предложение загрузить заново. Двуязычное поле — `ru` и `en` рядом. Списки — порядок
    стрелками/перетаскиванием (`@dnd-kit`).
  - `CvVariantPage` (`/cv/:id`) — слева параметры и дерево элементов с переключателями
    (авто/включён/исключён), переопределения с «Вернуть к основе»; справа `<iframe>`
    предпросмотра; сверху ошибки, «Скачать PDF». Каждое изменение — PATCH переопределений
    (тексты — по уходу из поля).
- Карточка вакансии: «Резюме под вакансию» (диалог выбора родителя) / ссылки на варианты.
- Диалог отклика: «Вариант резюме» / «Файл».

## 8. Риски

- Вёрстка HTML ≠ LaTeX: перенос по мотивам; сверка глазами на реальных данных.
- Chromium в API-процессе — память; браузер закрывается после 5 мин простоя.
- Docker-образ: нужен Chromium для patchright — проверить, что он уже ставится для коннекторов.

# 021 — План: реестр компаний

## 1. Главное решение: привязка через нормализованную строку

`vacancies.company_id` колонкой **не храним**. Компания вакансии (и позиции) вычисляется:

```
va_company_norm(<json>->>'company')  =  company_names.norm  →  company_names.company_id
```

- `va_company_norm(text)` — SQL-функция `IMMUTABLE` (миграция): `lower`, `ё→е`, пробелы по краям
  убраны, повторные схлопнуты. Одна реализация на всех: индексы, фильтры, вставка имён
  (`norm` у `company_names` тоже считается ею, Python её не дублирует).
- Индексы по выражению: `vacancies (va_company_norm(effective_metadata->>'company'))`,
  `vacancy_groups (va_company_norm(metadata->>'company'))`.
- Объединение / разделение / переименование меняют только `company_names` / `companies` — вакансии
  и позиции не переписываются, `manual_metadata` не трогается (спека §2, критерий 4).
- API отдаёт `company_id` (спека §7) — вычисленный.

## 2. Модуль `vacancy_aggregator/companies/`

- `names.py` — чистые функции: `key(name)` (юр. формы, только буквы/цифры), `has_legal_form`,
  `translit_key` (латиница → кириллица, огрубление гласных), `word_prefix`, `similar` (difflib,
  ≥ 0,85, ключ ≥ 5). Тесты на написаниях приложения A.
- `registry.py` — работа с БД:
  - `ensure_sync(session, raws)` / `ensure(...)` — привязка новых написаний по спеке §3.1 (Core-
    запросы, работает и внутри flush); порядок — по числу вакансий убыв., при равенстве — без юр.
    формы: так при начальном наполнении каноническим становится самое частое написание (§6).
  - `sync_all(session)` — все непривязанные написания из `vacancies` и `vacancy_groups` + удаление
    мусора (§3.3: компания, ни одно имя которой не используется, без ручных имён и заметок).
  - `merge`, `split`, `rename`, `set_notes`, `mark_distinct`, `duplicates` (подсказки §3.2 с учётом
    отклонённых пар), `company_ids_of(raws)`.
  - SQL-помощники: `company_id_expr(json_expr)` (скалярный подзапрос), `same_company_norms(...)`.
- Хук: в `db/models.py` `after_flush_postexec` после пересчёта позиций — `ensure_sync` для компаний
  изменённых вакансий и пересчитанных позиций (сбор пишет через ORM). Страховка — `sync_all` при старте
  API (`lifespan`) и CLI `va companies`.

## 3. Миграция `0020_company_registry`

- Функция `va_company_norm`, таблицы `companies (id, name, notes, created_at)` + уникальный индекс
  `lower(name)`, `company_names (id, company_id FK cascade, name, norm UNIQUE, key, origin,
  created_at)` + индекс `key`, `company_distinct_pairs (a_id, b_id, PK, a<b, FK cascade)`, два
  индекса по выражению.
- Данные миграция не заполняет: код ключа живёт в пакете и меняется, а миграция должна быть
  стабильной. Наполнение — `sync_all` при старте (`va db upgrade` → старт API), CLI
  `va companies`.

## 4. Применение (спека §4)

- **Фильтр ленты**: параметр `company` остаётся списком строк (сохранённые ссылки ленты работают);
  значение — каноническое название или любое имя; совпадение — все нормы имён этих компаний
  (+ сама норма значения, если имени ещё нет). Фасет компаний — канонические названия с числом
  вакансий; непривязанные — как есть.
- **Поиск**: если `key(q)` совпадает с ключом какого-то имени — `OR` позиция этой компании.
- **Автолинковка**: `_company()` → `coalesce(company_id::text, va_company_norm(...))`, пустое —
  как раньше.
- **Доска**: `q` по компании — также по именам и каноническому названию компании.
- **Ответы**: `VacancyItem` + `company`, `company_id`, `company_raw`, `company_notes`,
  `company_applications`, `company_last_application` (дата, этап, итог); `VacancyDetail` +
  `company_info` (имена, заметки, отклики). Компания пункта ленты — по метаданным позиции
  (лента показывает их), карточки — по метаданным вакансии.
- Отклики в компанию: один запрос на страницу — все отклики владельцев с `company_id` из
  страницы, считаются по группам ≠ своей.
- Фильтр `applied_to_company`: `EXISTS` отклика вакансии другой группы с той же компанией.
- TG-уведомления, LLM-письмо, доска — каноническое название.

## 5. API

`routes/companies.py`: `GET /companies`, `GET /companies/{id}`, `PATCH /companies/{id}`
(`name`, `notes`), `POST /companies/{id}/merge {from_id}`, `POST /companies/names/{id}/split`,
`GET /companies/duplicates`, `POST /companies/distinct {a_id, b_id}`.
Ошибки: переименование в занятое название — 409; отделение единственного имени — 422.

## 6. Фронтенд

- `api/types.ts`, `api/hooks.ts` — типы и хуки компаний.
- `components/CompaniesTab.tsx` — вкладка настроек `/settings/companies`: таблица, поиск,
  сортировка, фильтры, диалог компании (переименовать, заметки, имена с «отделить», объединить,
  отклики), блок «Возможные дубли».
- `components/CompanyBlock.tsx` — блок «Компания» в карточке вакансии (§4.3).
- `VacancyCard` — каноническое название, иконка заметок компании (popover), бейдж «N откл.».
- `Application.tsx` — предупреждение в диалоге отклика; `BoardPage` — название и бейдж.
- `FiltersPanel` — фильтр «откликался в компанию».

## 7. Риски

- Расхождение нормы в Python и SQL — исключено: норма только в SQL.
- Вставка в `after_flush_postexec` — Core-запросами, без ORM-объектов (без повторного flush).
- Гонка двух сессий за одно написание — `ON CONFLICT (norm) DO NOTHING`.
- Подсказки на ~1200 компаниях: difflib с `real_quick_ratio`/`quick_ratio` и фильтром длины —
  проверено в приложении A за доли секунды.

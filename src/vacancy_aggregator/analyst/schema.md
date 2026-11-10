# База вакансий: схема `analyst` (PostgreSQL 17, только чтение)

Вакансии собраны с площадок (hh.ru, talanto, hirify, rvc, Хабр Карьера, getmatch, GeekJob) и из
Telegram-каналов. Все таблицы ниже — представления схемы `analyst`; к ним можно обращаться и без
префикса схемы.

## Таблицы

- `vacancies` — вакансия, одна строка на публикацию.
  - `id`; `position_id` — позиция (одна работа, опубликованная на нескольких площадках, — одна позиция);
  - `source_id` — источник (лента), `platform` — площадка источника (`hh`, `talanto`,
    `telegram`…; `manual` — добавлена вручную). У полей площадок Telegram префикс `tg.`, а не
    `telegram.`;
  - `title`, `url`, `description` (полный текст);
  - `published_at` — когда опубликована (может быть пустой), `first_seen_at` — когда собрана,
    `last_seen_at` — когда видна в последний раз; время — `timestamptz`;
  - `is_archived` — снята с площадки; `hidden` — позиция скрыта пользователем;
    `has_notes` — у позиции есть заметки пользователя;
  - `company` (как написано в вакансии), `company_id` → `companies.id` (одна компания под
    разными написаниями);
  - `seniority`, `employment`, `english_level` — значения ниже;
  - `experience_min` — минимальный опыт, лет;
  - `salary_from`, `salary_to`, `salary_currency`, `salary_period`, `salary_gross`.
- `vacancy_skills` — навык вакансии: `vacancy_id`, `skill` (каноническое имя: `Python`,
  `PostgreSQL`…), `extracted` (true — найден в тексте, false — дан площадкой), `optional`
  («будет плюсом»), `min_years` (требуемый опыт, лет).
- `vacancy_specializations` (`vacancy_id`, `specialization`), `vacancy_work_formats`
  (`vacancy_id`, `work_format`), `vacancy_places` (`vacancy_id`, `place` — страна или город),
  `vacancy_tags` (`vacancy_id`, `tag`), `vacancy_contacts` (`vacancy_id`, `contact` — контакт
  для отклика: @username, почта, ссылка). У вакансии может быть несколько строк или ни одной.
- `vacancy_platform_fields` — поля, которые есть только у своей площадки: `vacancy_id`,
  `platform`, `field` (`hh.experience`, `rvc.track`, `tg.channel`…), `value` (jsonb),
  `value_text` (строка; список — через `, `). Список полей ниже.
- `companies` (`id`, `name`), `sources` (`id`, `platform`, `name`, `enabled`).
- `runs` — сборы вакансий: `id`, `source_id`, `status` (`success`, `partial`, `failed`…),
  `started_at`, `finished_at`, `fetched`, `created`, `updated`, `error`.
- Совпадение навыков вакансии с навыками пользователя (по его профилю резюме, как в ленте):
  - `vacancy_match` (`vacancy_id`, `score` — 0…100 %); вакансий без навыков здесь нет;
  - `vacancy_missing_skills` (`vacancy_id`, `skill`) — обязательные навыки, которых у
    пользователя нет;
  - `vacancy_short_skills` (`vacancy_id`, `skill`, `years`, `min_years`) — навыки, по которым не
    хватает лет опыта.

## Подводные камни

- **Вакансии и позиции.** «Сколько вакансий» — `count(*)` по `vacancies`; «сколько позиций /
  уникальных работ» — `count(DISTINCT position_id)`. Если вопрос не уточняет, считай позиции и
  скажи об этом.
- **Зарплата** в разных валютах (`salary_currency`) и за разный период (`salary_period`: месяц,
  час…), часто указана только одна граница. Сравнивая зарплаты, фильтруй по валюте и периоду;
  «300к» без валюты — рубли в месяц.
- **Дата:** «появилась за неделю» — по `COALESCE(published_at, first_seen_at)`.
- **Навыки** сравнивай без учёта регистра (`lower(skill) = lower('python')`); навык из текста
  (`extracted`) менее надёжен, чем данный площадкой.
- **Значения полей** — латиницей в нижнем регистре (`remote`, `senior`), см. списки ниже;
  не угадывай написание.
- **Поле площадки** есть только у вакансий своей площадки.
- **Скрытые** позиции (`hidden`) пользователь убрал из ленты; учитывай их, только если вопрос не
  просит иначе.
- Текст ищи через `ILIKE` или `~*`; для «вакансий по Python» надёжнее навык, чем заголовок.

# 030 — План: язык вакансии

## Модули

- `src/vacancy_aggregator/language/` — новый пакет (слой `cv | places | specializations`):
  - `lid.176.ftz` — модель fastText (CC-BY-SA 3.0), пакетные данные;
  - `detect.py` — чистка текста, абзацы, доли, `detect_languages(text, min_share) -> list[str]`;
    модель грузится лениво, один раз на процесс;
  - `names.py` — коды детектора → русские названия (для UI и `/metadata/fields`).
- Зависимость: `uv add fasttext-predict` (wheel без компиляции; `numpy` тянется им же).
- `config/models.py` — `VacancyLanguageSettings {mode, allowed, min_share}` в `Settings`
  (по умолчанию `hide`, `[ru, en]`, `0.2`; пустой `allowed` при `hide`/`delete` — ошибка);
  `HideReason`: `english` вместо старого `language`, новый `language`; чтение
  `hiding.reasons.language` → `english` (валидатор).
- `config/store.py` — `current_language_settings()` (кэш по mtime), чтобы экстрактор брал режим и порог,
  как реестры; при ошибке файла — умолчания.
- `extract/__init__.py` — `language` в `extract_metadata` (параметр `language:
  VacancyLanguageSettings | None`, по умолчанию — текущие настройки; при `off` — не заполняется).
- `fields.py` — `FieldSpec("language", "enum_list", "Язык вакансии", <коды детектора>)`.
- `domain/hide_reasons.py` — причины `english` («Английский», `english_level`) и `language`
  («Язык вакансии», `language`); «улучшение» языка — появился разрешённый: `improved(field, old,
  new, allowed)`; `hide_watch` пробрасывает `allowed`.
- `domain/vacancies.py` — `upsert_vacancy(..., language=VacancyLanguageSettings)`: при создании в
  режиме `hide`, если вакансия одна в позиции (не слинкована автоматически) и ни один язык не
  разрешён — скрыть позицию (`hide_reasons=["language"]`, `hidden_auto`, снимок);
  `UpsertResult.auto_hidden`.
- `domain/deletion.py` — `exclude_new(session, source_id, item, reason="language")`; исключения
  получают `reason`; список с фильтром по причине.
- `runs/pipeline.py` — в режиме `delete` новая неразрешённая вакансия → исключение вместо
  сохранения; счётчики `hidden_language`, `deleted_language` в `RunResult` и `runs`.
- `notify/telegram_bot.py` — строки «🈳 Скрыто по языку: N», «🈳 Удалено по языку: N»; не повод
  для сводки; автоскрытые не в списке новых.
- `domain/stats.py` — «Скрыто» без `hidden_auto`.
- `domain/groups.py` — `set_hidden` сбрасывает `hidden_auto` (скрыла сама пользователь — уже не
  авто; «Показать» — тоже).
- `domain/feed.py` + API — фильтры `language` (`none` — не определён), `language_outside`
  («Не на разрешённых»), `hidden_auto`; фасеты.
- Аналитик — миграция представления `analyst.vacancies` (+`language`), `analyst.positions`
  (+`hidden_auto`), описание в `analyst/schema.py`.

## Миграция 0035

- `vacancy_groups.hidden_auto boolean default false`;
- `exclusions.reason text default 'manual'` + `CHECK`;
- `runs.hidden_language`, `runs.deleted_language int default 0`;
- `hide_reasons`: `language` → `english`; `saved_filters.query`: `hide_reasons=…language…` →
  `english`;
- представления аналитика (как 0032 — пересоздание).

## Фронтенд

- `lib/hideReasons.ts`, `api/types` — причины `english` / `language`.
- Настройки «Основное»: раздел «Язык вакансии» (режим, языки, порог).
- Лента: фильтр «Язык вакансии» + «Не на разрешённых» + «Скрыта автоматически», бейджи шапки;
  бейдж языков в карточке; пометка «скрыта автоматически».
- «Исключённые вакансии»: столбец и фильтр «Причина».
- Источники: счётчики прогона.

## Риски

- Скорость: ~3 мс на вакансию по абзацам — незаметно для сбора; `va extract` по 4000 — ~15 с.
- Тесты, вызывающие `extract_metadata`, получат поле `language` — ожидаемые словари в тестах
  поправить (или тесты, сравнивающие весь словарь, — передать `off`).
- Старый `hiding.reasons.language` в YAML пользователя — читается как `english`.

# 007 — План

Спека: [spec.md](spec.md).

## 1. Реестр (`skills/`, чистые функции)

- `skills/registry.py`: `SkillEntry(name, synonyms, not_skill)`; `parse_registry(data) ->
  Registry` (ошибки — `RegistryError(errors)`: пустое название, дубль названия/синонима без учёта
  регистра — с названиями обоих навыков, невалидная регулярка `/…/`).
- `Registry`:
  - `version` — sha256 канонического JSON записей (не текста файла: правка комментариев не
    вызывает переизвлечения);
  - `find(text) -> list[str]` — канонические названия (без «не навыков») по первому вхождению.
    Строковые синонимы — одна общая регулярка-альтернатива (длинные первыми), `re.I`, границы
    `(?<![^\W_])…(?![^\W_])` (не буква и не цифра), пробелы синонима → `\s+`; найденное
    сопоставляется синониму через словарь `casefold` + схлопнутые пробелы. Регулярки — каждая
    отдельно, с учётом регистра;
  - `canonical(name) -> str | None | NOT_SKILL` — название навыка площадки целиком: словарь
    строковых синонимов, затем `fullmatch` регулярок;
  - `normalize(names) -> list[str]` — §3.2 спеки: канонические, неизвестные как есть,
    без повторов (casefold), «не навыки» выброшены.
- Пустой реестр (`Registry.empty()`) — экстрактор навыков не находит, нормализация только
  схлопывает регистр.

## 2. Файл (`skills/store.py`)

- `SkillStore(path)`: `load()` по mtime (как `ConfigStore`), хранит **последний валидный**
  реестр и ошибки текущего файла (`errors`); нет файла — пустой реестр без ошибок.
- `version()` — хэш текста файла (для 409), `check_version`.
- `add(entry)`, `update(name, entry)`, `delete(name)` — правка round-trip документа ruamel
  (`make_yaml`, `merge_into` из `config/store.py`), валидация всего реестра, атомарная запись
  (вынести из `ConfigStore.save_raw` в `config/store.write_atomic`). Файл с ошибками — правки
  отклоняются с этими ошибками.
- Путь: `EnvSettings.skills_path` (`VA_SKILLS_PATH`), по умолчанию `config_path.parent /
  "skills.yaml"`. `get_skill_store()` (`lru_cache`) и `current_registry()` — для экстрактора,
  API и воркера.

## 3. Экстрактор и merge

- `extract_metadata(text, *, ignore_usernames, registry=None)` — `skills: [names]`
  (`registry` по умолчанию — `current_registry()`); `extract_tags` — только хэштеги, `_TECH`
  удаляется (его содержимое — в начальный `skills.yaml`).
- `build_source_metadata(platform, extracted, registry)`:
  - навыки площадки → `registry.normalize` (детали `min_years`/`optional` площадки сохраняются
    у первого вхождения);
  - навыки из текста, которых нет среди навыков площадки (casefold), — после них с
    `extracted: true`; навыков площадки нет — поле `extracted` целиком, без отметок.
- Исходные названия площадки — новая колонка `vacancies.platform_skills jsonb` (список строк,
  `NULL` — не дала): `reextract` строит навыки площадки из неё, а не из нормализованных.
- `vacancies.skills_version text` — `Registry.version`, с которым извлечены метаданные;
  пишется в `upsert_vacancy` и `reextract`.
- `merge._confirmed_only` — у навыков площадки выкидываются элементы с `extracted`; `_union`
  уже собирает навыки без лишних ключей. `fields.validate_value` (`skill_list`) молча убирает
  `extracted` (в `manual_metadata` отметки нет).

## 4. Миграция 0010

- `platform_skills` из `source_metadata->'skills'` (имена) там, где
  `metadata_origin->>'skills' IS DISTINCT FROM 'extracted'`; `skills_version` — `NULL`
  (все вакансии устаревшие → воркер переизвлечёт).

## 5. Переизвлечение

- `domain/vacancies.reextract_stale(sessionmaker, registry_getter)` — как `autolink.maintain`:
  advisory lock `skills`, пачки по 200 вакансий с `skills_version IS DISTINCT FROM version`,
  каждая — своя транзакция; версия реестра проверяется перед каждой пачкой (новая версия —
  следующие пачки берут её, уже обработанные снова станут устаревшими и попадут в выборку).
- `reextract(session, source_id)` (`va extract`) — та же функция на одну вакансию
  (`reextract_one`), ставит версию.
- Воркер: `_skills_loop` — при старте, по изменению `skills.yaml` (`awatch` на каталог, как у
  настроек) и раз в `DEDUP_INTERVAL_S`; невалидный файл — ошибка в логе, реестр прежний.

## 6. API (`api/routes/skills.py`)

- `GET /skills` → `{skills: [{name, synonyms, not_skill, vacancies}], version, path, errors,
  stale, total}`; `vacancies` — число вакансий, у которых навык есть в эффективных метаданных
  (`effective_metadata->'skills'`, без учёта регистра), `stale`/`total` — переизвлечение.
- `POST /skills` `{skill, version}`; `PUT /skills/{name}` `{skill, version}`;
  `DELETE /skills/{name}?version=` — 409 при устаревшей версии, 422 с ошибками валидации,
  404 — нет навыка.
- `GET /skills/unknown` → `[{name, vacancies}]` — по `platform_skills` всех вакансий через
  `Registry.canonical` (неизвестные: `None`), группировка casefold, показывается самое частое
  написание; по убыванию числа вакансий.
- Начальный `config/skills.yaml` — в git.

## 7. UI

- Типы и хуки: `SkillEntry`, `SkillsOut`, `UnknownSkill`; `useSkills` (опрос раз в 3 с, пока
  `stale > 0`), `useUnknownSkills`, `useSaveSkill` (add/update/delete; после — инвалидация
  `skills`, `skills-unknown`, `facets`, ленты).
- `SettingsPage`: вкладка «Навыки» (`/settings/skills`) без общих «Сохранить» / «Отменить».
  `components/SkillsTab.tsx`: поиск, таблица (название, синонимы-чипы, «не навык», вакансий,
  действия), модалка навыка (название, `TagsInput` синонимов, «не навык»), «Неизвестные
  навыки» — таблица с действиями «Добавить как навык», «Синонимом к …» (Select по реестру),
  «Не навык»; статус переизвлечения; ошибки файла — Alert; 409 — Alert с «Загрузить заново».
- `MetadataTable`:
  - навыки с `extracted` — серым с подсказкой «из текста»; есть такие — кнопка «Подтвердить»
    (сохраняет список без отметок); «подтверждено» сравнивает без отметок;
  - автокомплит навыков — сначала канонические названия реестра;
  - в редакторе навыков у названия не из реестра — `+` («Добавить в реестр»): меню
    «Новый навык» / «Синоним к …» (та же модалка).

## 8. Риски

- Плоские синонимы-короткие слова (`go`, `r`, `ts`) дают ложные срабатывания — в начальном
  реестре такие только регулярками / не заводятся; правится пользователем.
- Нормализация меняет `source_metadata` → пересчёт позиций (006) на всех вакансиях при первом
  переизвлечении: пачками, в фоне.

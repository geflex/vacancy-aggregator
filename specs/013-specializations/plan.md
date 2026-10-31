# 013 — План

## 1. Реестр (backend)

- `skills/registry.py` — сопоставление переиспользуется как есть:
  - `Registry(search_names=False)` — название записи в тексте не ищется, только синонимы
    (нужно для `fallback`, где название — не синоним);
  - `check_unique(entries, noun=...)` — тексты ошибок «навык»/«специализация».
- Новый пакет `specializations/`:
  - `registry.py` — `SpecializationEntry(name, synonyms, fallback)`,
    `SpecializationRegistry(entries)` внутри держит два `Registry`: основной (название +
    `synonyms`) и запасной (`fallback`, `search_names=False`). `find(title)` — основной, если пусто —
    запасной. `version` — хэш содержимого. `parse_specializations(data)` — корень
    `specializations:`; запись проверяется через `skills.registry.parse_entry` (те же правила
    синонимов и регулярок), `fallback` — тем же разбором; уникальность — по `synonyms + fallback`.
  - `store.py` — `SpecializationStore`. Из `SkillStore` выделяется база `RegistryStore`
    (загрузка по mtime, версия файла, `_edit`, add/update/delete) с параметрами: корневой ключ,
    разбор, YAML-узел записи, ошибка «не найдено». `SkillStore` остаётся с `set_categories`.
- `config/env.py` — `specializations_path` (`VA_SPECIALIZATIONS_PATH`, по умолчанию рядом с
  `settings.yaml`).
- `config/specializations.yaml` — начальное наполнение (§5).

## 2. Извлечение и переизвлечение

- `extract_metadata(..., specializations=None)` → `specialization: specializations.find(title)`,
  `title` — первая непустая строка (как у грейда).
- Колонка `vacancies.skills_version` хранит **версию словарей извлечения** — хэш версий обоих
  реестров (`extraction_version(skills, specializations)` в `domain/vacancies.py`). Миграция не
  нужна: после выкладки версия у всех вакансий «устареет» и воркер переизвлечёт базу один раз.
- `reextract_one(vacancy, registry, specializations)`, `reextract_stale(sessionmaker, registry,
  specializations)` — геттеры обоих реестров; `skills_stale(version)` — по общей версии.
- `upsert_vacancy` — пишет общую версию.
- Воркер: `_watch_skills` следит за обоими файлами, ошибки обоих реестров — в лог.

## 3. API

- `routes/specializations.py`: `GET/POST /specializations`, `PUT/DELETE /specializations/{name}`
  (версия файла, 409/422 — как у навыков), `GET /specializations/unmatched` — названия вакансий без
  эффективной специализации, сгруппированные по `key(title)`, самое частое написание, по убыванию.
- Число вакансий у специализации — по `effective_metadata.specialization` (строки).
- `stale/total` — как у навыков, по общей версии (и в `GET /skills` тоже — иначе прогресс навыков
  никогда не дойдёт до нуля).
- `/metadata/fields`: варианты `specialization` — названия реестра; константа `SPECIALIZATIONS`
  удаляется.
- `deps.py`: `SpecializationStoreDep`.

## 4. Frontend

- `api/types.ts`: `SpecializationEntry`, `SpecializationsOut`, `UnmatchedTitle`;
  `api/hooks.ts`: `useSpecializations` (опрос, пока `stale > 0`), `useUnmatchedTitles`,
  `useEditSpecialization`.
- `SkillDialogs.tsx`: `SynonymsInput` экспортируется, с параметром `label`.
- `components/SpecializationsTab.tsx` — таблица, поиск, диалог (название, «Синонимы»,
  «По умолчанию»), «Без специализации» с меню «Добавить как специализацию» / «Синонимом к …»
  (диалог: фрагмент названия — поле, предзаполнено названием целиком, + выбор специализации).
- `SettingsPage`: вкладка «Специализации» (`/settings/specializations`).
- `VacancyCard.MetaBadges`: специализации первыми, без занятости, «от N лет» после грейда
  (`lib/` — склонение).

## 5. Начальный реестр

По названиям в базе на 2026-10-31: Backend (fallback — «язык + developer»), Frontend, Fullstack,
Mobile, Embedded, Data Engineer, Data Analyst, Data Scientist, AI/ML, DevOps/SRE, QA,
Системный аналитик, Бизнес-аналитик, Security, Сисадмин/Сети, Support, Management, 1С.
Проверка — скрипт по всем названиям дев-БД: распределение и выборка «без специализации».

## 6. Тесты

- `tests/test_specializations.py`: `find` на списке реальных названий (критерии 1–2), fallback,
  валидация (дубли между synonyms/fallback, регулярки), версия, seed-файл валиден, правки store
  сохраняют комментарии, файл с ошибкой — прежний реестр.
- `tests/test_skills_db.py` → общая версия; новый db-тест: переизвлечение по смене реестра
  специализаций, ручное значение не трогается; API `/specializations` и `/unmatched`.

## 7. Риски

- Разовое полное переизвлечение базы после выкладки (~1800 вакансий, секунды).
- Регулярка fallback для Backend даёт ~5% ложных — принято в спеке.

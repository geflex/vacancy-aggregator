# 018 — План

Спека: [spec.md](spec.md).

## 1. Модель (`cv/model.py`)
- `SkillOptions` (`hide_in_skills`, `hide_in_stacks`, `hide_achievements`: `bool | None`,
  `alias: str | None`) — и в профиле, и в переопределениях; `None` = наследуется.
- `SkillCategory` (`id`, `name: Text`, `skills: list[str]`) — `Profile.skill_categories`.
- `Profile.skill_options: dict[str, SkillOptions]`; `Overrides.skills: dict[str, SkillOptions]`;
  `CompanyOverride.stack_order: list[str]`. Удаляются `Profile.hidden_skills`, `Profile.skill_order`,
  `Overrides.excluded_skills`, `Overrides.hidden_skills`.
- Старые ключи понимаются валидатором `mode="before"` (чистые функции `cv/legacy.py`): воркер и
  API читают документы до переноса; `skill_order` профиля без категорий просто отбрасывается.

## 2. Перенос (`cv/legacy.py`, `domain/cv.py`)
- Чистые `upgrade_profile(doc, categories)`, `upgrade_overrides(doc)`, `registry_categories(yaml)`
  (категории и состав из сырого `skills.yaml`, без `Registry`).
- `migrate_018(session, skills_path)` при старте API (рядом с `backfill`): профиль и версии без
  `skill_categories`, переопределения вариантов и основы снимков со старыми ключами. Номер версии
  профиля не меняется, хэши версий пересчитываются. JSON-импорт прогоняет те же функции.

## 3. Разрешение (`cv/resolve.py`)
- Эффективные настройки навыка = профиль ← переопределения (по полям, по `key`).
- Стек компании: профиль + добавленные − убранные, порядок `stack_order`; `RCompany.stack` —
  видимые отображаемые имена; новое `RCompany.skills` — канонические, видимые хоть где-то (для опыта).
- Достижения: `hidden_by` = скрытые с `hide_achievements` ∪ убранные из стека компании; проверка
  «не в стеке» — по стеку до скрытия.
- «Навыки»: по `skill_categories` профиля; `RSkillGroup.category` = id, `skills` — отображаемые,
  новое `names` — канонические; порядок: `skill_order[id]` варианта, затем порядок категории.
  Предупреждение о повторе отображаемого имени.
- Новые поля итогового резюме — со значениями по умолчанию (старые `ResolvedCv` снимков читаются).

## 4. Опыт, «Навыки вакансии», переименование
- `match.variant_experience` — по `RCompany.skills`.
- `cv/skills.vacancy_skills` — причины `hidden` / `stack_hidden` / `removed` / `no_category`.
- `cv/refs.py` — `skill_categories[].skills`, ключи `skill_options` / `skills`, `stack_order`.

## 5. Реестр
- Удалить категории из `SkillEntry`/`Registry`/store, эндпоинт `PUT /skill-categories` и схемы;
  парсер игнорирует ключи `categories`.

## 6. Frontend
- `types.ts`, hooks (без `useSetCategories`).
- Профиль «Каталоги»: редактор категорий (порядок, ru/en, навыки), таблица настроек навыков.
  Карточка компании: стек — `SortableSkills` с добавлением/удалением.
- Вариант: таблица настроек (унаследованное/своё, сброс строки), стек компании с перетаскиванием
  и пометкой «скрыт в стеках», «Навыки вакансии» — новые причины и «показать».
- «Настройки → Навыки»: без категорий. Справка контекста шаблонов.

## 7. Проверка
- Тесты: перенос (эквивалентность итога на документах старого формата), настройки, порядок
  стека, категории, переименование, реестр без категорий.
- Стенд на копии dev-БД: итоги всех вариантов и основ снимков до/после совпадают (TXT), UI.

## Риски
- `config/skills.yaml` в основном checkout с незакоммиченными правками — файл в ветке не трогаем.
- После переноса правка навыка в реестре из UI переписывает его узел без `categories` — нормально,
  категории уже в профиле.

## Правка 2026-11-14: группы в варианте (§3.8)
- Модель: `CategoryOverride {include, name, skills: {навык: bool}}`, в `Overrides` —
  `skill_categories: {id: CategoryOverride}` и `category_order`. Миграции нет (JSON переопределений).
- `cv/categories.py`: `variant_categories(группы профиля, переопределения)` — итоговые группы в порядке
  варианта; `orphan_groups` — переопределения удалённых групп без названия. Resolver, «Навыки вакансии»
  (`cv/skills.py`) берут группы варианта; переименование навыка — `refs.rename_in_overrides`.
- Frontend: `lib/cvCategories.ts` (зеркало `variant_categories`), `variant/SkillGroups.tsx` вместо
  «Порядка в группах»; подсказки «переопределено» для новых путей; «где упоминается» — по группам
  варианта. Стек профиля — пометки как в варианте (§6.3).

# Спецификации (SDD)

Проект ведётся по Spec-Driven Development: **сначала спека, потом код**.

## Процесс

1. **Spec** (`spec.md`) — что и зачем: требования, сценарии, модель данных, контракты, критерии приёмки.
   Без деталей реализации, кроме зафиксированных архитектурных решений.
2. **Review** — открытые вопросы в спеке закрываются до перехода к плану. Статус → `Approved`.
3. **Plan** (`plan.md`) — как: модули, библиотеки, миграции, порядок работ, риски.
4. **Tasks** (`tasks.md`) — нарезка плана на маленькие проверяемые задачи с чекбоксами.
5. **Code** — реализация строго по задачам. Если по ходу выясняется, что спека неверна или неполна —
   сначала правим спеку, потом код.

## Статусы

`Draft` → `Approved` → `Implemented`. Изменения после `Approved` — через правку спеки
с записью в разделе «История изменений».

## Структура

```
specs/
  NNN-short-name/
    spec.md
    plan.md
    tasks.md
```

## Бэклог

Идеи и задачи, которые ещё не попали в спеку, живут в
[GitHub Issues](https://github.com/geflex/vacancy-aggregator/issues), а не в файле
`specs/backlog.md` — он удалён. Перенесённые пункты сохранили номер `Bxx` в заголовке
(например, `B44. Иерархия навыков`), поэтому ссылки «бэклог B44» в спеках указывают на issue;
новые задачи называются по существу и упоминаются по номеру.

Перед реализацией issue оформляется как обычно: правка действующей спеки (с записью в «Историю
изменений») или новая спека `specs/NNN-*/`. Метки, связь с PR и актуализация статуса — в
`CLAUDE.md`, раздел «GitHub Issues: бэклог и задачи».

## Реестр

| #   | Название                                   | Статус |
|-----|--------------------------------------------|--------|
| 001 | [Агрегатор вакансий (MVP)](001-vacancy-aggregator/spec.md) | Implemented |
| 002 | [Работа с вакансией: отклики, этапы, приоритет](002-applications/spec.md) | Implemented |
| 003 | [Веб-коннекторы v2: пресеты, как пользователь](003-web-connectors-v2/spec.md) | Implemented |
| 004 | [Автоматическая линковка дублей](004-auto-linking/spec.md) | Implemented |
| 005 | [Данные вакансии по ссылке на площадку](005-follow-links/spec.md) | Implemented |
| 006 | [Позиции: общий слой группы, слияние метаданных, сравнение](006-positions/spec.md) | Implemented |
| 007 | [Реестр навыков](007-skills-registry/spec.md) | Implemented |
| 008 | [Редактирование свойств: picker, подсветка, отмена](008-property-picker/spec.md) | Implemented |
| 009 | [Редактор резюме](009-cv-editor/spec.md) | Implemented |
| 010 | [Редактор резюме v2: LaTeX, шаблоны, основные навыки](010-cv-editor-v2/spec.md) | Implemented |
| 011 | [Кэш PDF резюме, удобство редактора, ранжирование по навыкам](011-cv-polish-ranking/spec.md) | Implemented |
| 012 | [Новые площадки: Хабр Карьера, GeekJob, getmatch](012-new-connectors/spec.md) | Implemented |
| 013 | [Специализация из названия вакансии](013-specializations/spec.md) | Implemented |
| 014 | [Срок отклика, дневная цель, статистика по дням](014-deadlines-goals/spec.md) | Implemented |
| 015 | [Генерация сопроводительного письма LLM](015-llm-cover-letter/spec.md) | Implemented |
| 016 | [Библиотека резюме: снимки, файлы, фильтры, копирование](016-cv-library/spec.md) | Implemented |
| 017 | [Версии профиля: копии и наследники снимков, отчёт о расхождении](017-snapshot-base/spec.md) | Implemented |
| 018 | [Навыки в резюме: настройки навыка, порядок в стеке, категории в профиле](018-cv-skill-options/spec.md) | Implemented |
| 019 | [Бэкап базы перед миграциями](019-db-backups/spec.md) | Implemented |
| 020 | [TeX-документы: резюме, свёрстанное вручную](020-tex-documents/spec.md) | Implemented |
| 021 | [Реестр компаний](021-company-registry/spec.md) | Implemented |
| 022 | [Локация вакансии: страна и город](022-places/spec.md) | Implemented |
| 023 | [Добавление вакансии по ссылке](023-add-by-link/spec.md) | Implemented |
| 024 | [История профиля резюме](024-profile-history/spec.md) | Implemented |
| 025 | [Аналитик: вопросы к базе вакансий обычным языком](025-sql-analyst/spec.md) | Approved |
| 026 | [Подготовка к собеседованию по вакансии](026-interview-prep/spec.md) | Implemented |
| 027 | [Чистка архитектуры backend: позиции без flush-хуков, границы слоёв, крупные модули](027-architecture-cleanup/spec.md) | Implemented |
| 028 | [История вакансии на площадке](028-vacancy-revisions/spec.md) | Implemented |
| 029 | [Причины скрытия и возврат при изменении условий](029-hide-reasons/spec.md) | Implemented |
| 030 | [Язык вакансии: определение и автоскрытие](030-vacancy-language/spec.md) | Implemented |
| 031 | [Резюме без уровней: базовые резюме и формулировки](031-cv-without-levels/spec.md) | Implemented |
| 032 | [Сравнение вариантов резюме](032-cv-compare/spec.md) | Implemented |
| 033 | [Английское имя компании и двуязычный снимок резюме](033-cv-company-english-and-snapshot-language/spec.md) | Implemented |
| 034 | [Генерация письма по снимку резюме и файлу из библиотеки](034-cover-letter-snapshot-files/spec.md) | Implemented |
| 035 | [Обновление hh и коннектор HireHi](035-hh-and-hirehi/spec.md) | Implemented |
| 036 | [Сбор: глобальный выключатель, перепроверка по наборам, архив на всех площадках](036-collection-switch-recheck-archive/spec.md) | Implemented |
| 037 | [Адаптация резюме под вакансию](037-cv-tailoring/spec.md) | Implemented |
| 038 | [Настройки уведомлений: что присылать и сводка по наборам фильтров](038-notification-settings/spec.md) | Implemented |
| 039 | [Шаблоны уведомлений, списки прогонов и дайджест](039-notification-templates/spec.md) | Implemented |
| 040 | [Надёжность прогонов: промежуточные результаты и доставка уведомлений](040-run-reliability/spec.md) | Implemented |
| 041 | [Справка по шаблону уведомлений и синтетические данные](041-notification-template-help/spec.md) | Implemented |
| 042 | [Дубли в карточке вакансии: вкладка, счётчики, похожесть по навыкам](042-duplicate-candidates/spec.md) | Implemented |
| 043 | [Страна удалёнки](043-remote-country/spec.md) | Implemented |
| 044 | [Журнал событий в файлах: логи прогонов и предупреждений](044-run-log-files/spec.md) | Implemented |
| 045 | [Чат по вакансии: свободные запросы, команды и ветки](045-vacancy-chat/spec.md) | Implemented |
| 046 | [Черновик сопроводительного письма в БД (B94)](046-cover-letter-draft/spec.md) | Implemented |
| 047 | [Дозаполнение метаданных вакансии LLM (B82)](047-metadata-fill/spec.md) | Implemented |
| 048 | [Первая и последняя публикация вакансии](048-vacancy-publication-dates/spec.md) | Implemented |
| 049 | [Индикатор фоновых задач в боковой панели](049-background-tasks-indicator/spec.md) | Implemented |
| 050 | [Библиотека промптов: отдельно от пресетов и моделей](050-prompt-library/spec.md) | Implemented |
| 051 | [Общий чат без привязки к вакансии](051-general-chat/spec.md) | Implemented |
| 052 | [Разбор ленты: пакетный сценарий в чате с предложенными действиями](052-feed-review/spec.md) | Implemented |
| 053 | [Память и дополнительные сведения профиля](053-memory-profile-extra/spec.md) | Implemented |
| 054 | [Разбор ленты: экран решений](054-review-screen/spec.md) | Implemented |
| 055 | [Команда как пресет: модели и параметры провайдера, единый `llm.yaml`](055-llm-command-preset/spec.md) | Implemented |
| 056 | [Сбор вакансий, которые не открылись в выдаче](056-recheck-skipped/spec.md) | Implemented |
| 057 | [Читаемость backend и постепенный рефакторинг](057-backend-readability/spec.md) | Draft |
| 058 | [Внешние резюме и их связь с библиотекой и откликами](058-external-cvs/spec.md) | Implemented |
| 060 | [Кастомные источники и выбор ленты при ручном добавлении](060-custom-sources/spec.md) | Implemented |
| 061 | [Назначение резюме при выборе для отклика](061-cv-purpose/spec.md) | Approved |

# 036 — Задачи

- **Спека:** [spec.md](spec.md) · **План:** [plan.md](plan.md)

## Конфиг и расписание

- [x] **T1.** `config/models.py`: `CollectionSettings` (`scheduled`, `recheck_interval`,
      `recheck_sets`, `archive_misses`), `Settings.collection`, `SourceBase.archive_misses`;
      удалить `edit_window`/`recheck_interval`/`Window`/`parse_window`. Тесты разбора на временном
      YAML: дефолты, валидация, старые ключи — предупреждение.
- [x] **T2.** `scheduler/worker.py`: не планировать при `collection.scheduled = false`; не
      запускать уже сработавшее; тест с фейковым планировщиком/батчем; ручной запуск работает.
- [x] **T3.** Почистить `config/settings.yaml` от `edit_window` (только эти строки), не трогая
      остальные правки пользователя.

## Данные

- [x] **T4.** Миграция `0038`: `vacancies.misses`, `vacancies.checked_at`, backfill из
      `vacancy_inputs.fetched_at`; `db/models.py`; тест миграции на временной БД.

## Коннекторы: архив

- [x] **T5.** `connectors/base.py`: `GoneError`; `Visit` → `NEW`/`KNOWN`, удалить `VisitFn` и
      `RunContext.visit_fn`; обновить сигнатуры/тесты. `human.open_start` возвращает `Response`.
- [x] **T6.** Все веб-коннекторы: убрать `Visit.WINDOW`, `404/410` → `GoneError`, если страница
      не разбирается; архивные страницы возвращать с `is_archived = True`.
- [x] **T7.** Явные признаки: talanto (закрытая страница), habr (410 + fixture), hirify
      («Эта вакансия в архиве»), rvc (баннер «may no longer be available»), hh/getmatch/hirehi —
      покрыть фикстурами и тестами.
- [x] **T8.** Разведка geekjob/hirehi на самых старых вакансиях dev-базы; снять фикстуры,
      добавить признак или оставить `404/410`/промах; тест.
- [x] **T9.** Telegram: убрать `edit_cutoff`, остановка на курсоре; тест, что старые посты не
      перечитываются, удалённое сообщение — `None`.

## Перепроверка

- [x] **T10.** Перенести `FeedQuery` в `domain/feed.py` (реэкспорт в API-схемах); проверить
      import-linter.
- [x] **T11.** `domain/recheck.py`: разбор query набора, `due_by_sets` (позиции по фильтрам,
      архивные/интервал/лимит/порядок), «мои навыки» и `expired_on`; тесты на временной БД.
- [x] **T12.** `domain/hide_watch.due_hidden`: давность по `Vacancy.checked_at`, общий интервал.
- [x] **T13.** `runs/checks.py`: применение проверки (успех/промах/порог/`GoneError`), порог
      источника; юнит-тесты с фейковым коннектором.
- [x] **T14.** `runs/recheck.py`: общая перепроверка скрытых + наборы, дедуп, один коннектор,
      лимит; `runs/refresh.py` через тот же помощник (промах ниже порога — «N из M»).
- [x] **T15.** `runs/pipeline.py`: убрать `visit_fn`/окно, вызвать новую перепроверку; в
      `domain/revisions.py`/`upsert_vacancy` — `closed` вместо `collect` при архивации.
      Тесты пайплайна.

## UI

- [x] **T16.** `SettingsPage.tsx`: переключатель автоматического сбора, интервал, порог,
      мультиселект наборов.
- [x] **T17.** `SettingsForm.tsx`: убрать окно/интервал, добавить порог источника;
      `SourcesPage.tsx`: подпись о выключенном автоматическом сборе; типы `sources.ts`.
      Проверка `npx tsc -b && npx oxlint`.

## Проверки и документация

- [x] **T18.** Тесты коннекторов на фикстурах; тесты перепроверки/архива; `ruff`, `mypy`,
      `lint-imports`, `pytest`.
- [x] **T19.** Живые проверки на стенде копии dev-БД (настройки, набор, архив после промахов),
      `stand.py cleanup`.
- [x] **T20.** Обновить `README.md` (возможности, настройки, команды), `specs/README.md`
      (статус Implemented), заметки в 028 §3.6/029 §4.4 (кто теперь задаёт интервал).
- [x] **T21.** Коммиты: спека отдельно, код отдельно; PR в `main`.
- [x] **T22.** Уточнение промаха и ошибки площадки (§5.3, критерии 21–22): `5xx`/`429`/сеть/TLS/
  таймаут/капча/заглушка с `200` — ошибка площадки, `misses` не растёт; ложная архивная метка rvc
  (только «Job no longer available» без описания) — фикстуры живой и закрытой страниц.

# 028 — Задачи

- [x] T1. Входные данные: `NormalizedVacancy.inputs`, `from_inputs` во всех коннекторах (сбор и
      `fetch_one` идут через неё), `connectors/followed.py`, `connectors/inputs.py`; `tg.views` убран —
      тесты на фикстурах: `reparse(inputs) == item` для каждой площадки.
- [x] T2. Миграция 0029, модели; `domain/revisions.py`; `upsert_vacancy(origin=…)`, `refresh`,
      `by_link`, `pipeline` — тесты `db`: критерии 1–15.
- [x] T3. Окно правок: `Window`, `edit_window`/`recheck_interval`, `ctx.visit`, циклы семи веб-
      коннекторов — тесты: критерии 16–17.
- [x] T4. API: ревизии, `revisions_count`/`edited_at`, фильтр `edited`, статистика `edited` — тесты
      `db`: критерии 18–19.
- [x] T5. Фронт: история на странице вакансии, фильтр, колонка статистики, поля формы источника;
      `tsc` + `oxlint`.
- [x] T6. `stand.py --inputs` (критерий 20), `CLAUDE.md`, `README.md`.
- [x] T7. Живая проверка на стенде, спека → Implemented.
- [x] T8. Смена источника данных поста (страница открылась на повторной попытке) — без ревизии
      (§3.5, критерий 21).

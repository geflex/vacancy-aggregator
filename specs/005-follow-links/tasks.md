# 005 — Задачи

Спека: [spec.md](spec.md) · План: [plan.md](plan.md).

- [x] T1 Настройка `follow_links`, миграция `followed_url` (P1)
- [x] T2 `vacancy_ref` у коннекторов, `find_target` — тесты на списках URL (P2)
- [x] T3 Переход в прогоне: наложение данных, сохранённые данные, ошибки, ключевые слова (P3)
- [x] T4 Повторные попытки и refresh (P3)
- [x] T5 API и фронт: бейдж, «данные с …», «Показать пост», настройка источника (P4)
- [x] T6 Приёмка §5 (тесты; живой прогон @pythonrabota → talanto и @hirifyme_bot → hirify во временной базе)
- [x] T7 Раскрытие редиректов rvc `r/out` (§3, критерий 7; правка 2026-10-31)
- [x] T8 Статьи telegra.ph (§3.1, B36): `connectors/telegraph.py` (`vacancy_ref`, узлы → html,
  `fetch_one` через API), приоритет площадки в `find_target`, контекст перехода, фронт
  (бейдж, мультиселект), фикстура `tests/fixtures/telegraph/`; `tg-pythonrabota` в `settings.yaml`

# 007 — Задачи

План: [plan.md](plan.md).

- [x] T1. `skills/registry.py`: разбор, валидация, `find`, `canonical`, `normalize`, `version`;
  тесты (C#, .NET, CI/CD, Go-регулярка, пробелы, дубли синонимов, невалидная регулярка).
- [x] T2. `skills/store.py`: загрузка по mtime с последним валидным реестром, add/update/delete с
  сохранением комментариев, 409; `write_atomic` в `config/store.py`; `VA_SKILLS_PATH`; тесты.
- [x] T3. Начальный `config/skills.yaml` (из `_TECH` + частые навыки площадок, «не навыки»).
- [x] T4. Экстрактор: `skills` из текста, `tags` — только хэштеги, `_TECH` удалён;
  `build_source_metadata` — нормализация, дополнение с `extracted`; тесты на фикстурах.
- [x] T5. Миграция 0010 (`platform_skills`, `skills_version`), модели; `upsert_vacancy` и
  `reextract` пишут их; `merge._confirmed_only`, `validate_value` без `extracted`; тесты.
- [x] T6. `reextract_stale` + цикл воркера (старт, изменение файла, интервал); тесты.
- [x] T7. API `/skills`, `/skills/unknown`; тесты.
- [x] T8. UI: вкладка «Навыки», неизвестные навыки, статус переизвлечения.
- [x] T9. UI: карточка — навыки из текста, подтверждение, автокомплит реестра, «Добавить в реестр».
- [x] T10. Проверка на дев-базе: переизвлечение, критерии приёмки; статус спеки → Implemented.

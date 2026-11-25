# 047 — Задачи

## A. Конфигурация и пресеты

- [ ] T1. `llm/config.py`: `METADATA_STEPS`, `MetadataPreset`, `metadata_presets`,
  `default_metadata_preset`, перекрёстные проверки (spec §5.1)
- [ ] T2. `config/llm.yaml`: раздел `metadata_presets` с пресетом из спеки, комментарий о промпте
- [ ] T3. `frontend/src/api/types/llm.ts`: типы нового раздела; `StepPresets`-вид
  `MetadataPresets.tsx`, вывод в `LlmTab`
- [ ] T4. Тесты разбора конфига на временных файлах (`tests/llm/test_config.py`)

## Б. Вызов LLM

- [ ] T5. `metadata/schema.py`: `MetadataFillReply`, `RawSkill`, `reasons`; разбор и отбрасывание
  неизвестных/пустых полей
- [ ] T6. `metadata/prompts.py`: встроенный промпт шага `fill` (spec §4.4)
- [ ] T7. `metadata/material.py`: сборка входа (заголовок, данные площадки, описание с обрезкой
  12 000, текущие значения, справочники)
- [ ] T8. `metadata/material.py`: нормализация ответа — CEFR, `remote_country`, навыки,
  специализации, зарплата, дедупликация и предупреждения
- [ ] T9. `metadata/service.py`: `prepare` (пресет/провайдер/ключ), `writer_for`, вызов до трёх
  попыток, токены/время, `FillUnavailable`/`FillError`
- [ ] T10. Тесты схемы, входа и нормализации (`tests/metadata/`)

## В. Данные и merge

- [ ] T11. `db/models.py`: `Vacancy.filled_previous`; миграция `0045_vacancy_filled_previous`
- [ ] T12. `domain/source_metadata.py`: `keep_filled` (перенос `llm`, обновление
  `filled_previous`, навыки)
- [ ] T13. `domain/vacancies.py`: порядок `build` → `apply_remote_country` → `keep_filled` →
  `apply_place` в upsert и `reextract_one`
- [ ] T14. Тесты `keep_filled`: upsert, `reextract_one`, `va extract`, смена версии словарей,
  навыки, отсутствие старых данных

## Г. Домен и API

- [ ] T15. `domain/metadata_fill.py`: `propose` — сравнение с текущим, пропуск ручных, `skills`
  объединением, причины
- [ ] T16. `domain/metadata_fill.py`: `apply` — валидация, каноникализация, `remote_country`
  только при remote, `filled_previous`, `position_sync`
- [ ] T17. `domain/metadata_fill.py`: `reset` — восстановление/удаление поля, `place`, позиции
- [ ] T18. `api/schemas/metadata_fill.py`, `api/routes/vacancies/fill.py`: три эндпоинта и
  подключение роутера
- [ ] T19. Тесты домена и API с подменённым writer (`tests/domain/test_metadata_fill.py`,
  `tests/api/test_metadata_fill.py`)

## Д. Интерфейс

- [ ] T20. `frontend/src/api` — типы и хуки предложить/применить/вернуть
- [ ] T21. `MetadataFillModal`: пресет, запуск/повтор, таблица диффа с галочками, ошибки,
  токены/время, «Применить выбранное»
- [ ] T22. `VacancyPage`: кнопка «Дозаполнить» в блоке «Метаданные», доступность из `GET /llm`
- [ ] T23. `MetadataTable`: метка «дозаполнено», «на площадке: …», «вернуть исходное» с
  подтверждением
- [ ] T24. `tsc -b`, `oxlint`; проверить `xs`-поля и отсутствие карточки в карточке

## Е. Завершение

- [ ] T25. Гейты: `ruff check`, `ruff format --check`, `mypy`, `lint-imports`, `pytest`,
  `tsc -b`, `oxlint`
- [ ] T26. Живая проверка на стенде (копия dev-БД): вызов, дифф, применение, возврат, пересборка
- [ ] T27. README: кнопка, пресеты, происхождение `llm`, статус спек
- [ ] T28. Спека 047 → Implemented; записи в «Историю изменений» 001/043/006/015/025/028
- [ ] T29. #173: `/fill-metadata` в чате по вакансии на том же сервисе (отдельный PR)

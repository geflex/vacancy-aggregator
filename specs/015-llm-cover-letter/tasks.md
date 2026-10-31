# 015 — Задачи

План: [plan.md](plan.md).

## Backend

- [x] T1. `llm/config.py`: модели, `parse_config`, проверки, известные параметры; тесты.
- [x] T2. `llm/store.py` (`config/llm.yaml`, mtime, правки с комментариями) + `VA_LLM_PATH`; тесты.
- [x] T3. `llm/secrets.py` (`data/secrets.yaml`, `0600`, окружение как запас); тесты.
- [x] T4. `llm/prompt.py`: системный промпт по умолчанию, блоки вакансии и резюме без контактов; тесты.
- [x] T5. `llm/resume.py`: TXT/MD/PDF (`pypdf`), неподдерживаемые форматы; тесты.
- [x] T6. `llm/protocols.py` + `llm/client.py`: тела запросов anthropic/openai (в т.ч. PDF), разбор SSE, ошибки; тесты на MockTransport.
- [x] T7. Миграция `0015_llm_generations` + модель + `domain/generations.py`; тесты (db).
- [x] T8. `api/routes/llm.py`: конфиг, пресеты, ключи, история, сводка; тесты.
- [x] T9. `POST /vacancies/{id}/cover-letter` — поток NDJSON, запись истории, остановка; тесты.
- [x] T10. Отклик: `generation_id` → `applied`, формат MD; тесты.
- [x] T11. Начальный `config/llm.yaml`.

## Frontend

- [x] T12. Типы, `lib/llm.ts` (поток NDJSON).
- [x] T13. `ParamsEditor`, `PresetFields`.
- [x] T14. Вкладка настроек «LLM»: провайдеры, ключи, пресеты.
- [x] T15. `CoverLetterGenerator` в `ApplyModal`, `.md`, `generation_id`.
- [x] T16. Страница «Генерации»: таблица, фильтры, карточка с оценкой, сравнение, сводка.

## Проверка

- [ ] T17. Живая проверка генерации в браузере с реальным ключом; статус спеки → Implemented.
  2026-10-31: весь поток UI проверен на копии дев-базы с фейковым OpenAI-совместимым сервером (поток, остановка, ошибка провайдера, пресет из диалога, история, `applied`, сравнение, оценка). Осталось: реальный ключ провайдера.

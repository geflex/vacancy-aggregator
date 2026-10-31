# 015 — Задачи

План: [plan.md](plan.md).

## Backend

- [ ] T1. `llm/config.py`: модели, `parse_config`, проверки, известные параметры; тесты.
- [ ] T2. `llm/store.py` (`config/llm.yaml`, mtime, правки с комментариями) + `VA_LLM_PATH`; тесты.
- [ ] T3. `llm/secrets.py` (`data/secrets.yaml`, `0600`, окружение как запас); тесты.
- [ ] T4. `llm/prompt.py`: системный промпт по умолчанию, блоки вакансии и резюме без контактов; тесты.
- [ ] T5. `llm/resume.py`: TXT/MD/PDF (`pypdf`), неподдерживаемые форматы; тесты.
- [ ] T6. `llm/protocols.py` + `llm/client.py`: тела запросов anthropic/openai (в т.ч. PDF), разбор SSE, ошибки; тесты на MockTransport.
- [ ] T7. Миграция `0015_llm_generations` + модель + `domain/generations.py`; тесты (db).
- [ ] T8. `api/routes/llm.py`: конфиг, пресеты, ключи, история, сводка; тесты.
- [ ] T9. `POST /vacancies/{id}/cover-letter` — поток NDJSON, запись истории, остановка; тесты.
- [ ] T10. Отклик: `generation_id` → `applied`, формат MD; тесты.
- [ ] T11. Начальный `config/llm.yaml`.

## Frontend

- [ ] T12. Типы, `lib/llm.ts` (поток NDJSON).
- [ ] T13. `ParamsEditor`, `PresetFields`.
- [ ] T14. Вкладка настроек «LLM»: провайдеры, ключи, пресеты.
- [ ] T15. `CoverLetterGenerator` в `ApplyModal`, `.md`, `generation_id`.
- [ ] T16. Страница «Генерации»: таблица, фильтры, карточка с оценкой, сравнение, сводка.

## Проверка

- [ ] T17. Живая проверка генерации в браузере с реальным ключом; статус спеки → Implemented.

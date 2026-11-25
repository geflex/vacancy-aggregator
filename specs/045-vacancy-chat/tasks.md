# 045 — Задачи

## A. Конфигурация чата

- [x] T1. `config/env.py`: `VA_CHAT_PATH`, свойство `chat_path`
- [x] T2. `chat/config.py`: модели `chat.yaml`, разбор и проверки (spec §4.1)
- [x] T3. `chat/store.py`: перечитывание по mtime, последняя валидная версия, `version`, `save`
- [x] T4. `config/chat.yaml`, `chat/default_prompt.txt`: команды и промпты из спеки §4.1, §5.1
- [x] T5. `api/routes/chat.py`: `GET/PUT /chat/config`, перекрёстные ссылки с `llm.yaml`
- [x] T6. Тесты разбора и store (`tests/test_chat_config.py`)

## Б. Данные и ветки

- [x] T7. `db/models.py`: `ChatThread`, `ChatMessage` (spec §8.1)
- [x] T8. Миграция `0043_chat` с индексами
- [x] T9. `chat/threads.py`: создание/список/правка/удаление чатов
- [x] T10. `chat/threads.py`: путь активной ветки, соседи, `activate`, `/clear`, `/help`
- [x] T11. `chat/threads.py`: название по первому сообщению, `updated_at`, `stop_stale`
- [x] T12. Тесты домена на БД (`tests/test_chat_db.py`)

## В. Команды и контекст

- [x] T13. `chat/commands.py`: разбор `/id текст`, встроенные команды, `/help`
- [x] T14. `chat/context.py`: блоки `vacancy`/`resume`/`draft` с обрезкой
- [x] T15. `chat/context.py`: системная часть, история сегмента, бюджет и пометка об обрезке
- [x] T16. Тесты контекста и разбора (`tests/test_chat_context.py`)

## Г. Модель и поток

- [x] T17. `llm/protocols.py`: список сообщений в `build_request` для обоих протоколов
- [x] T18. `chat/service.py`: выбор пресета (чат/команда/фича), ключ, ошибки 409/422
- [x] T19. `chat/service.py`: отправка текста потоком, сохранение `done`/`stopped`/`error`
- [x] T20. `chat/service.py`: «Повторить» и правка сообщения (ветки)
- [x] T21. `chat/service.py`: `/clear`, `/help` без LLM

## Д. API

- [x] T22. `api/schemas/chat.py` и экспорт в `api/schemas/__init__.py`
- [x] T23. `api/routes/chat.py`: чаты, отправка/повтор/активация/детали, NDJSON
- [x] T24. `api/app.py`: роутер чата, `stop_stale` сообщений
- [x] T25. Тесты API с подменённым транспортом (`tests/test_chat_api.py`)

## Е. Интерфейс

- [x] T26. `frontend/src/api/types/chat.ts`, `api/chat.ts`: типы и хуки
- [x] T27. `ChatPage`: маршрут, список чатов, шапка (название/резюме/пресет/удаление)
- [x] T28. `MessageList`: сообщения, markdown, письмо, карточки, заметки, ошибки, версии
- [x] T29. `Composer`: подсказка `/`, чип команды, отправка/остановка, черновик в `localStorage`
- [x] T30. Детали сообщения (пресет, токены, инструкция, контекст) отдельным запросом
- [x] T31. Блок «Чат» на карточке вакансии
- [x] T32. Вкладка «Настройки → Чат» (команды, библиотека, лимиты, пресет)
- [x] T33. `react-markdown` в зависимостях фронта

## Ж. Черновик письма (046)

- [x] T34. `domain/cover_letter_draft.py`, миграция `0044_cover_letter_draft`
- [x] T35. `api/routes/drafts.py`: GET/PUT/DELETE черновика
- [x] T36. Диалог отклика: загрузка, автосохранение, «Продолжить черновик», «Очистить»
- [x] T37. Генерация письма пишет черновик; успешный отклик удаляет черновик
- [x] T38. `/cl-write` и «Сохранить как черновик» пишут черновик по правилу §7.2
- [x] T39. `/cl-eval` читает текущий черновик
- [x] T40. Тесты черновика (`tests/test_cover_letter_draft_db.py`)

## З. Фича-команды

- [x] T41. `llm/prompt.py`: «Пожелания пользователя» в письме (§7.2)
- [x] T42. `tailor`: «Пожелания пользователя» в запросе адаптации (§7.1)
- [x] T43. `interview`: `note` в контексте сессии и промпте `ask` (§7.4)
- [x] T44. `/cv-tailor`: адаптация, карточка, ссылка с `?adaptation=`
- [x] T45. `CvTailorPage`: открытие адаптации по `?adaptation=`
- [x] T46. `/interview-prepare`: карточка и `StartSessionModal` с «пожеланиями»
- [x] T47. Тесты интеграции фича-команд с заглушками

## И. Завершение

- [x] T48. Гейты: `ruff check`, `ruff format`, `mypy`, `lint-imports`, `pytest`,
  `tsc -b`, `oxlint`
- [x] T49. README: возможности, `config/chat.yaml`, `VA_CHAT_PATH`, статус спек, реестр
- [x] T50. Спеки 045/046 → Implemented, записи в «Историю изменений»; правки 002/015/026/037
- [x] T51. Живая проверка на стенде (API, миграции, страница чата; LLM-поток — тесты с подменённым транспортом)

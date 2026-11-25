# 046 — Задачи

## Домен и данные

- [x] T1. `db/models.py`: `CoverLetterDraft` (spec §4)
- [x] T2. Миграция `0044_cover_letter_draft`
- [x] T3. `domain/cover_letter_draft.py`: `get`, `upsert`, `delete`, пустой текст, источники
- [x] T4. Тесты домена (`tests/test_cover_letter_draft_db.py`)

## API

- [x] T5. `api/schemas/chat.py`: `DraftOut`, `DraftWrite`
- [x] T6. `api/routes/drafts.py`: GET/PUT/DELETE
- [x] T7. `api/routes/applications.py`: успешный отклик удаляет черновик
- [x] T8. `api/routes/llm.py`: завершённая генерация пишет черновик
- [x] T9. Тесты API черновика и удаления при отклике

## Интерфейс

- [x] T10. `frontend/src/api/types/chat.ts`, `api/draft.ts`
- [x] T11. `ApplyModal`: загрузка черновика, автосохранение с индикатором, ошибка/повтор
- [x] T12. `ApplyModal`: «Очистить черновик», восстановление варианта резюме
- [x] T13. Блок «Отклик»: «Продолжить черновик», подпись, `?apply=1`
- [x] T14. Генерация в модалке обновляет черновик (инвалидация запроса)

## Чат (045)

- [x] T15. `/cl-write`: запись черновика по правилу §7.2, кнопки «Сделать/Заменить черновиком»
- [x] T16. «Сохранить как черновик» для свободного ответа
- [x] T17. `/cl-eval`: блок `draft`, подпись «оценивается текущий черновик»
- [x] T18. «Очистить черновик» из чата

## Завершение

- [x] T19. Гейты: `ruff check`, `ruff format`, `mypy`, `lint-imports`, `pytest`, `tsc -b`, `oxlint`
- [x] T20. README и реестр спек; правки 002/015/045 в «Истории изменений»
- [x] T21. Живая проверка на стенде (API черновика и чата)

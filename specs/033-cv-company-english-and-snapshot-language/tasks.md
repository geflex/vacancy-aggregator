# 033 — Задачи

Спека: [spec.md](spec.md). План: [plan.md](plan.md).

## M1. Английское имя компании
- [x] 1. `Company.name_en: str | None` в `cv/model.py`; `CvCompany.name_en?` в
      `frontend/src/api/types/cv.ts`.
- [x] 2. Резолвер: в `en`-резюме `name_en`, если задано и не пустое, иначе `name`; в `ru` —
      `name`. Тесты.
- [x] 3. Редактор профиля: поле «Компания (EN)» со ссылкой на перевод. `profile_diff` —
      строка «название (EN)».
- [x] 4. Тест: старый профиль без `name_en` читается/сохраняется без ошибок.

## M2. Сборка на другом языке
- [x] 5. `lang` в `resolve`, `resolve_variant`, `build`, `build_text` (перекрывает
      `overrides.lang`, не меняя сохранённые переопределения). Тесты.

## M3. Снимок с двумя версиями
- [x] 6. Миграция: `cv_snapshots.alt` (JSONB, nullable); `CvSnapshot.alt` в `db/models.py`.
- [x] 7. `snapshot_of`: основная версия (как сейчас) + вторая лучшим усилием; `alt` целиком
      или ничего; `409 code="alt-unavailable"` без подтверждения; флаг
      `allow_single_language`.
- [x] 8. Удаление снимка — файлы `alt`; архив экспорт/импорт — `alt` и файлы.
- [x] 9. Тесты: две версии; вторая падает → 409; с флагом → снимок без `alt`; документ —
      без второй версии; дедупликация по основной версии.

## M4. API
- [x] 10. `CvSnapshotOut.alternates: [{lang, pdf_name, pdf_size, source_name}]`.
- [x] 11. `lang` у `GET /cv/snapshots/{id}/pdf|source|markdown|text` и у
      `GET /cv/variants/{id}/preview|pdf|source|markdown|text`.
- [x] 12. `allow_single_language` в `CvSnapshotTake` и в форме отклика; `code` в `http_error`
      и `ApiError`. Тесты API.

## M5. UI
- [x] 13. Страница снимка: переключатель RU/EN (если есть `alternates`), по умолчанию основной
      язык; влияет на предпросмотр и ссылки PDF/исходника.
- [x] 14. Предпросмотр варианта: переключатель RU/EN (по умолчанию язык варианта), не меняет
      вариант; влияет на предпросмотр и кнопки PDF/исходника.
- [x] 15. Диалог «Сделать снимок» и диалог отклика: подтверждение «создать только на основном
      языке» по `code="alt-unavailable"`, повтор с флагом.
- [x] 16. `npx tsc -b && npx oxlint`.

## M6. Завершение
- [x] 17. `ruff check`, `ruff format`, `mypy`, `pytest`; живая проверка на стенде.
- [x] 18. Обновить `README.md` (возможности/список спек) и `specs/README.md` (статус).
- [x] 19. PR в `main`.
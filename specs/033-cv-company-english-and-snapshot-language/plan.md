# 033 — План

Спека: [spec.md](spec.md).

## 1. Затрагиваемые модули

| Слой | Файл | Что |
|---|---|---|
| Модель CV | `cv/model.py` | `Company.name_en: str \| None` |
| Резолвер | `cv/resolve/resolver.py` | выбор имени компании по языку; параметр `lang` у `resolve` |
| Сборка | `domain/cv/building.py`, `domain/cv/variants.py` | `lang` у `build`/`build_text`/`resolve_variant` |
| Снимки | `domain/cv_library/snapshots.py` | вторая версия целиком, `alt`, подтверждение |
| Модель БД | `db/models.py`, миграция | `cv_snapshots.alt` (JSONB, nullable) |
| Архив | `domain/cv_library/archive.py` | `alt` и его файлы |
| API | `api/schemas/cv.py`, `api/routes/cv/library.py`, `api/routes/cv/variants.py`, `api/routes/applications.py` | `alternates`, `lang` у выводов, `allow_single_language`, `code` |
| Ошибки | `api/routes/cv/_common.py`, `frontend/src/api/client.ts` | `code` в ответе и `ApiError` |
| Фронтенд | `api/types/*`, `pages/CvProfilePage.tsx`, `components/cv/TakeSnapshotModal.tsx`, `pages/CvSnapshotPage.tsx`, `pages/CvVariantPage.tsx`, `components/Application.tsx` | поля, переключатели, подтверждение |

## 2. Порядок работ

1. **Компания.** Поле `name_en` в модели, резолвер (EN → `name_en` иначе `name`), UI профиля,
   `CvCompany` в TS, diff профиля. Тесты резолвера на оба языка и фолбэк.
2. **Язык сборки.** Параметр `lang` в `resolve`, `resolve_variant`, `build`, `build_text`
   (перекрывает `overrides.lang`). Тесты: сборка варианта на другом языке не меняет сохранённый.
3. **Снимок.** `snapshot_of`: собрать основную и вторую версии; при ошибке второй и без
   `allow_single_language` — `CvError(409, …, code="alt-unavailable")`; при подтверждении —
   снимок без `alt`. Сохранение/удаление/экспорт `alt`. Миграция колонки.
4. **API.** `alternates` в `CvSnapshotOut`; `lang` у `pdf|source|markdown|text` снимка и у
   варианта; `allow_single_language` у создания снимка и отклика; `code` в ошибках.
5. **UI.** Переключатели RU/EN на странице снимка и в предпросмотре варианта; вторая ссылка
   PDF/исходника по языку; подтверждение «только основной язык» в диалоге снимка и в отклике.
6. **Проверки.** `ruff check/format`, `mypy`, `pytest`; для фронта `npx tsc -b && npx oxlint`;
   живая проверка на стенде (`scripts/stand.py up`).

## 3. Риски и решения

- **Дороговизна снимка.** Вторая версия — второй прогон LaTeX. Принято пользователем
  (обе версии целиком). Для HTML быстро.
- **Ошибки второй версии.** Чаще всего — нет перевода. Не блокируем снимок, но требуем
  подтверждения. Флаг `allow_single_language` снимает повторную сборку при повторе — сборка
  идёт заново; допустимо (редкий случай).
- **Старые снимки** без `alt` не достраиваются: UI не показывает переключатель.
- **Отклик.** Первый POST с `alt`-ошибкой откатывается целиком (снимок и отклик не созданы),
  повтор с флагом создаёт отклик один раз.
- **Имя компании и версии профиля.** `name_en` — обычное поле документа; старые версии
  читаются без него. Переопределений варианта не добавляем.

## 4. Миграция

- `alembic revision -m "add cv_snapshots.alt"` — `op.add_column("cv_snapshots",
  sa.Column("alt", postgresql.JSONB(), nullable=True))`. Данные не переносятся.
# 042 — План

- **Спека:** [spec.md](spec.md) (Approved)
- **Создано:** 2026-11-24

## 1. Модули и слои

| Слой | Изменение |
|---|---|
| `config/models.py` | `DedupSettings`: `skills_threshold` (0..1, по умолчанию 0.6), `skills_exclude_other_grade`, `skills_exclude_other_role` (по умолчанию `false`) |
| `config/settings.yaml` | те же ключи в блоке `dedup` |
| `domain/duplicates.py` (новый) | кандидаты по навыкам, счётчики, объединение с текстовыми кандидатами; чистые функции — отдельно, для тестов |
| `api/schemas/vacancies.py` | `SkillSimilarItem`, `DuplicatesCounts`, `VacancyDuplicates` |
| `api/routes/vacancies/links.py` | `GET /vacancies/{id}/duplicates` — маршрут только собирает ответ из `domain` |
| `frontend/src/api/types/vacancies.ts` | зеркало схем |
| `frontend/src/api/hooks/feed.ts`, `keys.ts` | `useDuplicates`, ключ `['duplicates', id, params]`, инвалидация после действий |
| `frontend/src/pages/VacancyPage.tsx` | вкладки «Вакансия»/«Дубли» в URL, счётчики, перенос блоков, новый блок навыков |
| `frontend/src/pages/SettingsPage.tsx` | порог по навыкам и две галочки в блоке «Дедупликация» |

Слои соблюдены (027): роут не ходит в БД, запросы и расчёт — в `domain/duplicates.py`;
`domain` может импортировать `companies`, `similarity`, `db`.

## 2. Backend

### 2.1 Настройки

`DedupSettings` получает три поля с валидацией pydantic (`ge=0, le=1`, булевы). Валидация YAML
общая: `Settings` разбирается при сохранении, ошибка отклоняет файл. Существующая проверка
`auto_link_threshold >= similarity_threshold` не меняется.

### 2.2 `domain/duplicates.py`

Чистые функции:

- `skill_set(metadata) -> list[str]` — канонические имена из `skills` (`name`, `strip`, пустые
  отброшены), без учёта регистра и пробелов по краям; порядок и повторы — как в наборе
  (для списка общих навыков порядок текущей вакансии).
- `dice(a, b) -> float` — коэффициент Дайса; у пустого набора — 0.
- `skills_pass(grade_a, grade_b, role_a, role_b, *, skip_grade, skip_role) -> bool` — отсечение:
  сравниваются только заданные у обеих сторон значения; роль — пересечение множеств
  (без учёта регистра).

Асинхронные:

- `find(session, vacancy, dedup, *, text_threshold, skills_threshold, skip_other_grade,
  skip_other_role) -> Found`:
  - отклонённые пары — `LinkRejection` по текущей вакансии (обе стороны);
  - текст — `similarity.search.find_similar` (хранимые пары, иначе вживую), минус отклонённые;
    `text_stale = is_stale(vacancy, dedup)` для подсказки «похожесть пересчитывается»;
  - навыки — компания через `companies.registry.refs_of` (нет компании/её нет в реестре — пусто),
    вакансии всех написаний компании одним запросом (`va_company_norm`), кроме своей группы и
    отклонённых; степень и отсечения считаются в памяти; сортировка `(-score, id)`; у кандидата —
    не больше 10 общих навыков;
  - счётчики: `linked` — другие участники группы, `pending` — участники с `link_pending`,
    `text`/`skills` — длины списков.

### 2.3 API

`GET /api/vacancies/{id}/duplicates`:

```
text_threshold: float | None (ge=0, le=1)      -> dedup.similarity_threshold
skills_threshold: float | None (ge=0, le=1)    -> dedup.skills_threshold
skip_other_grade: bool | None                  -> dedup.skills_exclude_other_grade
skip_other_role: bool | None                   -> dedup.skills_exclude_other_role
```

Ответ: `counts {linked, pending, text, skills}`, `text: [SimilarItem]`,
`skills: [SkillSimilarItem{vacancy, similarity, common}]`, `text_stale: bool`.
Неизвестный id — 404. `/vacancies/{id}/similar` не меняется.

### 2.4 Проверки

- Юнит-тесты `tests/test_duplicates.py`: Дайс, наборы навыков, отсечения грейда/роли.
- Тест в `tests/test_api.py`: счётчики, списки, компания реестра, порог 0, отклонение пары,
  линковка из другой группы, 404.

## 3. Frontend

- Состояние вкладки — параметр `tab` в URL через `replace`; при «Вакансия» параметр убирается,
  остальные параметры (`rank_by` и т.п.) сохраняются.
- Один запрос `/duplicates` с порогами и галочками; его данные кормят и счётчики, и блоки.
  Значения по умолчанию — из `settings.effective.dedup`.
- Липкая шапка правой панели (`Sticky`): счётчики (Badge; ноль приглушён, клик работает) и
  строка вкладок. Клик по счётчику открывает «Дубли» и прокручивает к блоку (`scrollIntoView`).
- Вкладка «Вакансия» — «Отклик», «Интервью», «Заметки», «Компания», «Метаданные».
- Вкладка «Дубли» — «Слинкованные дубли», «Похожие по тексту», «Похожие по навыкам»,
  «Слинковать по id» внизу. Слайдеры и галочки меняют только текущий запрос.
- Ошибка загрузки — `QueryStatus`; при отсутствии данных числа счётчиков — `—`.
- Инвалидация `['duplicates']` после линковки, подтверждения, отклонения и т.п. — через
  `useInvalidateVacancies`.

## 4. Документация

- `spec.md` → `Implemented`, запись в «Историю изменений» (при реализации).
- `specs/README.md` → статус 042 `Implemented`.
- `README.md`: вкладка «Дубли» и счётчики, похожесть по навыкам, новые настройки, статус.
- `specs/backlog.md`: B65 — частично реализован (§7 спеки).

## 5. Риски

- Порог навыков 0 отдаёт все вакансии компании: ответ может быть большим. Оценка компаний на
  dev-БД — в приложении A спеки; при необходимости лимит вынесем в отдельную спеку.
- Пометка `text_stale` отражает только несовпадение сохранённых пар с настройками; если пары
  пересчитаны, но порог пользователя выше сохранённого — это не «пересчёт», подсказки нет.
- Липкая шапка внутри своей прокручиваемой колонки (>=75em) и под шапкой приложения на узких
  экранах — проверять в обеих раскладках.

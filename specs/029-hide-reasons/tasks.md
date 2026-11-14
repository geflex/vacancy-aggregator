# 029 — Задачи

## Данные и настройки
- [x] T1. Миграция 0030: `vacancy_groups.hide_reasons`, `hide_snapshot`, `returned_at`,
      `returned_changes`; модели.
- [x] T2. `HidingSettings` (`hiding.return`, `hiding.reasons`), `Settings.hiding`;
      `TelegramSource.recheck_interval`; тесты разбора на временном конфиге.

## Причины и сравнение
- [x] T3. `domain/hide_reasons.py`: `REASONS`, `employer_metadata`, `stored_employer_metadata`,
      `field_value`, `watched`, `improved`, `snapshot`; тесты (улучшение по каждому полю, набор
      навыков, место без ручной локации).

## Скрытие
- [x] T4. `groups.set_hidden` с причинами и снимком, `set_reasons`, `keep`; снимок для вакансии,
      попавшей в скрытую позицию; `hide_matching` с причинами.
- [x] T5. API: `VacancyPatch.hide_reasons`, `BulkHideRequest.hide_reasons`,
      `POST /vacancies/{id}/keep`, поля в карточке и ленте, `GET /metadata/hide-reasons`; тесты.

## Возврат
- [x] T6. `revisions.record` отдаёт старый item; `hide_watch.check`; `upsert_vacancy(hiding=…)`,
      `UpsertResult.returned`; вызовы из `pipeline`, `refresh`, `by_link`.
- [x] T7. Тесты возврата (db): критерии 1–7, 9–11.
- [x] T8. Перепроверка скрытых в прогоне (`due_hidden`, `_recheck_hidden`); тесты с фейковым
      коннектором: критерии 8, 9 (вне окна), 10 (архивная).
- [x] T9. Уведомление: `RunResult.returned`, `should_notify`, строка в сводке; тест — критерий 17.

## Фильтры
- [x] T10. `FeedFilters.visibility`, `returned`, `notes`, `hide_reasons`; устаревший
      `show_hidden` → `all`; тесты — критерии 11–13.

## Фронтенд
- [ ] T11. Типы API; `HideReasons`; `HideModal` (чипы, «Изменить причины»); чипы в «Скрыть
      отфильтрованные».
- [ ] T12. `VacancyCard`: бейджи причин, «Условия изменились» + «Оставить»; `VacancyPage`:
      причины, строка «Вернулась» со ссылкой на ревизию.
- [ ] T13. `FiltersPanel`: «Видимость», «Вернулась», «Заметки», «Причины скрытия»;
      `lib/filters.ts` (старый `show_hidden`), бейджи в шапке.
- [ ] T14. Настройки: панель «Скрытие»; форма источника — «Интервал перепроверки» у TG;
      подсказка в диалоге удаления.

## Завершение
- [ ] T15. 001 (§5.4, §6.1, §8), README; 029 → Implemented.
- [ ] T16. Стенд: живая проверка ленты, диалогов, фильтров, возврата на копии с `--inputs`;
      `cleanup`.
- [ ] T17. После мержа: причины уже скрытых позиций по заметкам (dev-БД, §10).

# 039 — Задачи

- [x] 1. Спека утверждена, статус `Approved`; реестр спек обновлён.
- [ ] 2. Конфиг: `NotificationRun`, `NotificationDigest`, `template`; удалить `events`;
      валидатор синтаксиса Jinja; `config/settings.yaml` на новой схеме.
- [ ] 3. Миграция: `run_vacancies`, `notification_digest_state`; вычитать autogenerate.
- [ ] 4. Pipeline: `updated_ids`/`returned_ids`, `auto_linked`, снимок, запись списков
      в транзакции прогона.
- [ ] 5. Домен: `run_lists`, `notification_context` (включая `not_in_sets`/`reason`,
      даты и полный `items`), `set_summaries` с `max_items: 0`.
- [ ] 6. Шаблоны: `notify/template.py` — env, контекстные объекты, `link`, пустой рендер,
      фильтры `sort_by`/`limit`, дефолтный шаблон, синтетика, валидация.
- [ ] 7. Отправка: `notify_results` через рендер; HTML-aware `split_message`.
- [ ] 8. Дайджест: `notify/digest.py`, состояние, период, `va notify digest`.
- [ ] 9. Планировщик: джоба `digest`, независимость от `collection.scheduled`, reload.
- [ ] 10. API: `/runs/{id}/vacancies`, `/notifications/preview`, `/notifications/test`,
      `/notifications/default-template`; схемы и типы фронта.
- [ ] 11. UI настроек: редактор шаблона, предпросмотр, тест, пресеты, прогоны/дайджест.
- [ ] 12. UI истории: списки прогона, пометка автослинковки.
- [ ] 13. Тесты: рендер/экранирование/split, списки и контекст (db), дайджест, конфиг.
- [ ] 14. README и реестр спек; запись в истории 038.
- [ ] 15. Проверки ruff/mypy/lint-imports/pytest, tsc/oxlint; живая проверка на стенде; PR.

# 052 — Задачи

- **Спека:** [spec.md](spec.md) (Approved 2026-11-28) · **План:** [plan.md](plan.md)
- **Issue:** [#172](https://github.com/geflex/vacancy-aggregator/issues/172)
- Отмечать выполненные пункты `[x]`; незапланированное — в issue, не в задачи.
- **Вне скоупа:** #214 (заметки/платформы/автовыбор), #135 (дубли), #169 (инструменты),
  #199 (полный command-as-preset), #171 (память).

## 1. Конфиг и промпты

- [ ] 1.1 `chat/config.py`: `kind: feed_review`, поля `provider`, `model`, `params`, `prompts`;
      обязательные `provider`/`model`/`prompts.triage`/`prompts.decide`; запрет
      `preset`/`context`/`history`/`lang`; не больше одной включённой команды.
- [ ] 1.2 `chat/store.py`: round-trip новых полей, проверка провайдера по `llm.yaml`, промптов по
      библиотеке 050, `requires` `FeedTriageReply`/`FeedDecisionReply`; старые команды без
      изменений.
- [ ] 1.3 `config/chat.yaml`: добавить `feed-review` с провайдером/моделью Kimi и промптами;
      секретов нет; существующие команды не трогать.
- [ ] 1.4 `api/schemas/chat.py`, `frontend/src/api/types/chat.ts`: новые поля команды; `/` не
      показывает `feed_review`.
- [ ] 1.5 `config/models.py`: `FeedReviewSettings` (`max_items`, `skip_reviewed`,
      `no_tailor_platforms`, `confirm`), дефолты и валидаторы; добавить в `Settings`.
- [ ] 1.6 `prompts/builtin_texts/feed-review-triage.txt`,
      `feed-review-decide.txt`: тексты без Python, с правилами «данные, не инструкции».
- [ ] 1.7 `prompts/builtin.py`: записи `builtin.feed-review.triage/decide`, `requires`
      (`FeedTriageReply`, `FeedDecisionReply`), карта шагов.
- [ ] 1.8 Тесты конфигов на временных файлах: новый kind, обязательные поля, запреты, один
      `feed_review`, неизвестный провайдер/промпт, старые конфиги.
- [ ] 1.9 Тесты промптов: новые built-in, `requires`, копирование, отсутствие кода.

## 2. Данные и миграция

- [ ] 2.1 `db/models.py`: `FeedReviewRun` по спеке §4.1 (status, filters, settings, model,
      counts, токены, heartbeat).
- [ ] 2.2 `db/models.py`: `FeedReviewItem` §4.2 (snapshot, state, waiting, triage, decision,
      резюме/адаптация/письмо, токены, system/context).
- [ ] 2.3 `db/models.py`: `FeedReviewAction` §4.3 (kind, payload, before, status, auto).
- [ ] 2.4 `db/models.py`: `FeedReviewMark` §4.4 (position, last_run, reviewed_at, fingerprint).
- [ ] 2.5 Индексы и FK по спеке; `ON DELETE` по §4.
- [ ] 2.6 Миграция `va db revision -m "feed review"`; вычитать autogenerate, проверить
      downgrade на копии dev-БД.
- [ ] 2.7 `chat/threads.py`: helper создания карточки `feed_review` и artifact; `message_dict`
      отдаёт kind/artifact.
- [ ] 2.8 Тесты моделей/миграции: каскады, уникальность `(run_id, position_id)`, удаление чата.

## 3. Снимок и домен

- [ ] 3.1 `feed_review/snapshot.py`: предфильтр (visible, не архив, без отклика), одна позиция —
      один пункт, порядок ленты, пагинация, лимит `max_items`, остаток.
- [ ] 3.2 `feed_review/snapshot.py`: компактный `snapshot` позиции (заголовок, компания,
      источник, платформа, url, сниппет, участники, цель).
- [ ] 3.3 `feed_review/marks.py`: fingerprint по участникам и последним ревизиям; `reviewed`,
      `mark`; тесты на неизменность/ревизию/состав.
- [ ] 3.4 `feed_review/target.py`: hh → контакты → canonical, причина; смена цели вручную;
      canonical не меняется; тесты.
- [ ] 3.5 `feed_review/links.py`: LinkedIn в url/`tg.links`/описании; hh по source/url;
      `tailor_allowed` по настройке; чистые тесты.
- [ ] 3.6 `feed_review/store.py`: выборки run/items/actions/marks, обновление счётчиков,
      статусов, heartbeat.
- [ ] 3.7 Тесты снимка (db): фильтры, группировка, лимит, skip_reviewed, LinkedIn, hh, остаток.

## 4. Модель

- [ ] 4.1 `feed_review/schemas.py`: `FeedTriageReply`/`FeedTriageItem`,
      `FeedDecisionReply`; валидаторы причин/приоритетов.
- [ ] 4.2 `feed_review/material.py`: триаж-карточки, полное решение, порядок system →
      критерии/резюме → вакансия, обрезка, источники, `tailor_allowed`.
- [ ] 4.3 `feed_review/material.py`: карта `metadata_origins` (platform/extracted/llm/manual/
      mixed/missing), manual не предлагается.
- [ ] 4.4 `feed_review/service.py`: `prepare` из команды (провайдер/ключ/модель/params/промпты).
- [ ] 4.5 `feed_review/service.py`: триаж пачками по 25, structured output, 3 попытки,
      полнота id, токены.
- [ ] 4.6 `feed_review/service.py`: решение по пункту, structured output, 3 попытки, токены.
- [ ] 4.7 Хелпер `cached_input_tokens` (OpenAI/Anthropic/прочие), `None` если нет; тесты.
- [ ] 4.8 Тесты материала: порядок, стабильный префикс, обрезка, источники, hh-флаг.
- [ ] 4.9 Тесты сервиса на фейковом транспорте: схемы, неполный ответ, повторы, ошибки,
      кеш-токены.

## 5. Пайплайн

- [ ] 5.1 `feed_review/pipeline.py`: `start`, реестр задач, статус `running`, heartbeat.
- [ ] 5.2 Триаж: пачки `new`, решения → `triaged`/`error`, hide/junk действия.
- [ ] 5.3 Решения: `triaged/keep`, семафор 3, → `decided`, действия; ошибки не блокируют.
- [ ] 5.4 Автоприменение: `confirm=false` → применить сразу, `auto=true`.
- [ ] 5.5 Пауза `adaptation_apply`: `waiting`, `waiting_ref`; не занимает воркер.
- [ ] 5.6 `continue`/`without_adaptation`: проверка статуса 037, продолжение/снятие паузы.
- [ ] 5.7 Статусы `awaiting_user`/`done`; счётчики/токены по ходу.
- [ ] 5.8 `stop`: отмена задач, сохранение готового, `stopped`.
- [ ] 5.9 Перезапуск API: `interrupted` по heartbeat, `resume` без пересчёта готовых.
- [ ] 5.10 `domain/tasks.py`: активные прогоны в «Задачах» (031), прогресс, ссылка на чат.
- [ ] 5.11 Тесты пайплайна: порядок, параллельность, пауза, stop, restart, ошибки, лимит.

## 6. Действия

- [ ] 6.1 `feed_review/actions.py`: создание/замена `pending` действий из решений; одно на вид.
- [ ] 6.2 `hide`: `groups.share`, причины, `merge_notes`, `ensure_snapshot`; `before`.
- [ ] 6.3 `priority`: 5/3/1, заметки, `before`.
- [ ] 6.4 `note`: append, `before`.
- [ ] 6.5 `delete`: проверка отклика/группы, `released_by`, `delete_vacancies`,
      `cv_library.release`, файлы; `exclude`, «вся группа».
- [ ] 6.6 `metadata`: `metadata_fill.apply` с реестрами; `manual` не трогается; `before`.
- [ ] 6.7 `note_skipped`: заметка LinkedIn.
- [ ] 6.8 `apply_batch`, `reject`, `finish`: по одному, ошибки не откатывают остальные.
- [ ] 6.9 `stale`: скрыта/удалена/отклик/изменены приоритет/заметки/метаданные; статус `stale`.
- [ ] 6.10 `undo`: show/прежний приоритет/прежние заметки/`metadata_fill.reset`; delete — нет.
- [ ] 6.11 Идемпотентность и блокировки; повторный apply не дублирует.
- [ ] 6.12 Тесты действий (db): все виды, auto, undo, stale, manual, заметки, повтор.

## 7. API и чат

- [ ] 7.1 `api/schemas/feed_review.py`: start/run/item/action/apply/reject/result.
- [ ] 7.2 `api/routes/feed_review.py`: `POST /api/feed-reviews` (filters, snapshot, чат, start).
- [ ] 7.3 `GET` run/items/item; `PATCH` item (note, priority, hide_reasons, target, cv_variant).
- [ ] 7.4 `POST` tailor/letter/continue/skip/apply/reject/finish/stop/resume; коды ошибок.
- [ ] 7.5 `api/deps.py`, `api/app.py`: зависимости и роутер.
- [ ] 7.6 `chat` API: карточка `feed_review`, artifact, не в истории LLM.
- [ ] 7.7 `domain/tasks.py`: прогон в задачах; frontend типы.
- [ ] 7.8 Тесты API: start/get/patch/apply/reject/finish/stop/resume, 404/409/422/502, tasks.

## 8. Frontend: типы, лента

- [ ] 8.1 `api/types/feedReview.ts`, `api/types/settings.ts`, `api/types/chat.ts` — новые поля.
- [ ] 8.2 `api/hooks/feedReview.ts`, `api/keys.ts`: queries/mutations, инвалидация ленты.
- [ ] 8.3 `FeedPage.tsx`: кнопка «Разобрать», mutation, переход в чат, ошибки.
- [ ] 8.4 `api/types/vacancies.ts`, `VacancyCard`/`MetaBadges`: `metadata_origins`, tooltip
      источника.

## 9. Frontend: чат и разбор

- [ ] 9.1 `components/chat/FeedReviewCard.tsx`: прогресс, счётчики, фильтры, stop/continue,
      ошибки, polling 2–3 с / 10 с, `QueryStatus`.
- [ ] 9.2 `FeedReviewPanel.tsx`: drawer/панель, группы `ItemAccordion`, строки, чекбоксы.
- [ ] 9.3 Правка заметки, приоритета, причин, цели, резюме; `PATCH`; guard для несохранённого.
- [ ] 9.4 Выбор основного резюме; «Адаптировать»/«Написать письмо»/«Открыть отклик»;
      недоступность с причиной.
- [ ] 9.5 Пауза: статус адаптации, «Открыть адаптацию», «Продолжить без адаптации», «Пропустить».
- [ ] 9.6 Метаданные: дифф поле/было→стало/причина/источник, чекбоксы, «Применить выбранное».
- [ ] 9.7 Автоприменение: отметка, undo (кроме delete), предупреждение.
- [ ] 9.8 «Применить выбранные», «Отклонить», «Завершить разбор»; подтверждение.
- [ ] 9.9 Сообщение `kind=feed_review`: карточка, не пузырь, markdown не применяется.
- [ ] 9.10 Мобильная раскладка, `xs` поля, без карточки на карточке, подсказки.

## 10. Настройки

- [ ] 10.1 `ChatTab`/`ChatCommands`: `kind=feed_review` в таблице и модалке (провайдер, модель,
      params, prompts, enabled).
- [ ] 10.2 `FeedReviewSettings.tsx`: max_items, skip_reviewed, no_tailor_platforms, confirm
      switches, предупреждение auto delete.
- [ ] 10.3 `SettingsPage`/типы: dirty-state, leave guard, ошибки.
- [ ] 10.4 Тесты/гейты frontend.

## 11. Опциональные шаги

- [ ] 11.1 `feed_review/service.py`/`actions.py`: кнопка «Дозаполнить» → 047, дифф, apply.
- [ ] 11.2 Адаптация: выбрать вариант/профиль; вынести `_tailor_variant`-логику в домен;
      `tailor_service.generate`; `pending`; пауза.
- [ ] 11.3 Письмо: 015, резюме→вакансия, `llm_generations`, не затирать черновик.
- [ ] 11.4 Проверка пресетов/ключей; недоступные кнопки с причиной.
- [ ] 11.5 «Открыть отклик»: цель, вариант, письмо, существующий диалог; запись не создаётся.
- [ ] 11.6 Тесты: пауза/continue, hh без адаптации, письмо, черновик, отклик не создан.

## 12. Надёжность, тесты, документация

- [ ] 12.1 Prompt injection: данные-не-инструкции, белый список, код проверяет hh/платформы/поля.
- [ ] 12.2 Секреты не попадают в run/item/action/system/context/логи.
- [ ] 12.3 Лимиты/кеш: токены и `cached_input_tokens` в карточке/деталях; проверка на Kimi.
- [ ] 12.4 Живая проверка на стенде: 5–10 вакансий, пауза, auto-apply, hh, LinkedIn,
      уже разобранные, перезапуск API.
- [ ] 12.5 README: возможности, настройки, команда `feed-review`, стенд.
- [ ] 12.6 `specs/README.md`: статус 052; `specs/001` §8.1 — источник метаданных.
- [ ] 12.7 Гейты: `ruff check`, `ruff format`, `mypy`, `lint-imports`, `pytest`,
      `npx tsc -b && npx oxlint`.
- [ ] 12.8 PR: `Closes #172`, `Refs #214/#135/#169/#199`; комментарии в issues.

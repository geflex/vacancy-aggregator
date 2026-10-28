# 004 — План

Спека: [spec.md](spec.md).

## 1. Данные (миграция 0007)

- `vacancy_similarity(vacancy_id, other_id, score real)`, PK `(vacancy_id, other_id)`, обе FK
  `on delete cascade`, индекс по `other_id`. Пары хранятся **в обе стороны**: расчёт для X
  удаляет строки, где X с любой стороны, и пишет `X→Y` и `Y→X` для каждого найденного Y. Так
  список Y пополняется новой X без пересчёта Y.
- `vacancies`:
  - `similar_threshold real null`, `similar_limit smallint null` — с какими настройками посчитаны
    пары вакансии (`null` — не посчитаны). Вакансия устарела, если `similar_threshold` `null` или
    больше текущего `similarity_threshold`, или `similar_limit` меньше `max_candidates`. Изменение
    текста — пересчёт сразу.
  - `link_pending bool default false`, `link_score real null` — неподтверждённая автоссылка.
  - `pre_link jsonb null` — собственные `priority`/`notes`/`hidden` до автолинковки (для «Не дубль»).
- `link_rejections(vacancy_id, other_id)`, PK, обе FK cascade, тоже в обе стороны.
- `dedup_state` — одна строка: `auto_link_threshold`, `same_company_only`, с которыми последний раз
  выполнен проход автолинковки (`null`-строка — не выполнялся).

## 2. Домен

- `similarity/search.py`:
  - `store_similar(session, vacancy_id, dedup)` — живой `find_similar` (без исключения группы,
    лимит `max_candidates`) → перезапись пар, отметка `similar_threshold/limit`;
  - `find_similar` для API: из хранимых пар, если вакансия посчитана и запрос в пределах
    посчитанного (порог ≥ `similar_threshold`, лимит ≤ `similar_limit`), иначе живой расчёт.
- `domain/autolink.py`:
  - `auto_link(session, vacancy_id, dedup) -> bool` — правила спеки §3.2: вакансия не в группе,
    есть описание; лучшая пара ≥ порога, у которой есть описание, нет отклонения, нет конфликта
    откликов, (опционально) компании не различаются. Линковка — `groups.link` (общие данные 002)
    с `pending=True`: снимок `pre_link` присоединяемой (и второй, если группа новая), canonical —
    раньше найденная;
  - `confirm(vacancy_id)`, `confirm_group(group_id)`, `reject(vacancy_id, remember=True)` —
    «Не дубль»: `groups.unlink` + восстановление `pre_link` (и у оставшейся, если группа
    распалась), отклонение пар с оставшимися вакансиями группы;
  - `apply_settings(session, dedup)` — проход при изменении порога/галочки (§3.5): снять
    неподтверждённые ссылки, которые больше не проходят (без отклонения), затем `auto_link` для
    всех вакансий не в группе — от новых к старым; записать `dedup_state`.
- `groups.link` (ручная): снимает отклонения между сторонами, присоединённые стороны —
  подтверждены (`link_pending=false`, `pre_link=null`). `groups.unlink`: запоминает отклонения с
  оставшимися; если вакансия была не подтверждена — как «Не дубль» (восстановить данные).
- `upsert_vacancy(..., dedup=None)`: при `dedup` после изменения текста — `store_similar`, для
  новой вакансии — ещё `auto_link`; результат — `UpsertResult.auto_linked`. Вызовы: pipeline,
  refresh, ручное создание; PATCH текста — `store_similar`.

## 3. Воркер

- Задача `dedup_maintain` в `Worker`: при старте, после перечитывания настроек и раз в
  `POLL_INTERVAL` (дёшево, если делать нечего):
  1. устаревшие вакансии — `store_similar` пачками по 20 (своя транзакция на пачку);
  2. если что-то пересчитано или `dedup_state` не совпадает с настройками — `apply_settings`.
- Advisory lock `dedup`, чтобы проход не шёл в двух местах (CLI `va dedup` — тот же код).
- Риск: живой расчёт ~0,25 с на вакансию (2055 вакансий — ~9 мин полного пересчёта). На порядки
  больших базах — пакетный самоджойн LSH вместо поштучного (отдельная задача, если понадобится).

## 4. API

- `VacancyItem`: `link_pending`, `link_score`, `group_pending`; `GroupMember`: `link_pending`,
  `link_score`.
- `linked=pending` в фильтрах ленты: в группе вакансии есть неподтверждённая.
- `POST /vacancies/{id}/link/confirm`, `POST /groups/{id}/confirm`, `POST /vacancies/{id}/link/reject`.
- `GET /dedup/status`: `pending_groups`, `stale` / `total` (прогресс пересчёта).
- `GET /dedup/preview?threshold=&same_company_only=` — сколько вакансий не в группе слинковалось
  бы (по хранимым парам).
- `DedupSettings`: `auto_link_threshold: float | None = 0.7` (валидация ≥ `similarity_threshold`),
  `auto_link_same_company_only: bool = False`.

## 5. Уведомления

- `RunResult.auto_linked`; строка «автоматически слинковано: N» в сообщении; `changes` считает это
  изменением.

## 6. Фронт

- Блок группы в карточке: «не подтверждена, 87%», «Подтвердить» / «Не дубль», «Подтвердить все».
- Карточка в ленте: бейдж «авто — подтвердить» при `group_pending`.
- Фильтр «Слинкована»: + «Требует подтверждения»; ссылка «требуют подтверждения: N» в шапке ленты.
- Настройки, раздел дедупликации: порог автолинковки (с выключением), галочка компании, превью
  числа, статус пересчёта.

## 7. Тесты

- Домен/API (`db`): автолинковка новой вакансии (в группу и новая пара, canonical), без описания,
  отклонённая пара, конфликт откликов, компании; confirm/reject с восстановлением данных;
  ручная линковка снимает отклонение; `apply_settings` при повышении/понижении порога;
  `linked=pending`; хранимые пары и чтение «Похожих»; устаревание при смене настроек.
- Миграция 0007: модели совпадают с миграциями (существующий тест).
- Уведомление: строка о слинкованных.

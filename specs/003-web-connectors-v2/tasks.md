# 003 — Задачи

Спека: [spec.md](spec.md) · План: [plan.md](plan.md).

## A. Пресеты

- [x] A1 `WebSource`, `search_params()`, удалить `mode` у hh; `keywords: []` выключает фильтр
- [x] A2 Коннекторы hh/talanto/hirify/rvc: цикл по пресетам, `search_url`, курсоры по ключу пресета
- [x] A3 `search_urls` в API источников и ссылки на странице «Источники»
- [x] A4 Обновить `settings.yaml`, тесты

## B. Браузер v2

- [x] B1 Постоянный профиль на платформу + блокировка
- [x] B2 Не headless под Xvfb в docker; маскировка (patchright vs init-скрипты)
- [x] B3 Хелперы «как пользователь», логирование навигаций, снимки DOM в Recorder
- [x] B4 `block_resources` по умолчанию выкл. для веб-площадок; капча → понятная ошибка

## C. Площадки

- [x] C1 rvc: DOM, пагинация/«Load more», открытие кликом (`job=`)
- [x] C2 hirify: DOM, причина ошибки «нет списка», капча
- [x] C3 talanto: причина пропуска вакансии, DOM
- [x] C4 hh: DOM
- [ ] C5 Приёмка §6

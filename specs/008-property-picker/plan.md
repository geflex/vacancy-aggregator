# 008 — План

Спека: [spec.md](spec.md).

## 1. Backend: `POST /extract`

- `extract/mentions.py` — `find_mentions(text, registry) -> list[Mention(field, value, start,
  end)]`: **все** вхождения значений, которые экстрактор находит правилами, — чтобы подсветка
  (§4) и picker навыков (§5) совпадали с извлечением:
  - `skills` — новый `Registry.mentions(text)` (общая регулярка строковых синонимов +
    регулярки, `finditer`, без «не навыков»);
  - `location`, `work_format`, `employment`, `seniority` — `finditer` по словарям из
    `extract/rules.py`;
  - `english_level` — CEFR и слова уровней в строках с упоминанием английского (как
    `extract_english`), `upper-intermediate` — везде;
  - `salary_currency` — паттерны валют из `extract/salary.py` (`_CUR` по коду), словом.
- Позиции — в единицах UTF-16 (`utf16_offsets(text)` — префиксные суммы по символам вне BMP).
- Роут `api/routes/extract.py`: `ExtractIn {text: str ≤ 200 000}` → `ExtractOut {metadata,
  mentions}`; `metadata` — `extract_metadata(text)` (текущий реестр). Решение §7 спеки:
  синонимы enum-значений во фронт не передаются — подсветка берёт `mentions`.
- Тесты: `tests/test_extract.py` (mentions, UTF-16 с эмодзи), `tests/test_api.py` (роут).

## 2. Frontend: текст описания (`lib/textmap.ts`, чистые функции + DOM)

- `buildTextMap(root) -> {text, nodes: {node, start}[]}` — текст из текстовых узлов; между
  узлами разных блочных предков (и на `<br>`) — `\n`, чтобы `<li>Python</li><li>Go</li>`
  не склеивались.
- `rangeAt(map, start, end) -> Range`, `offsetOf(map, node, offset)`, `wordAt(map, offset)`
  (последовательность не-пробелов, по краям обрезаются `, . ; : ! ? ( ) « » " '`),
  `selectionOffsets(map, selection)`.
- Поиск значения (§4): `findValue(text, field, type, value, mentions)` → `[start, end][]`:
  строки — без учёта регистра, пробелы `\s+`, границы «не буква/цифра»; числа — цифры с
  разделителями и `Nk`/`Nк`; enum/`location`/навыки — `mentions` поля, плюс поиск подписи.
- Подсветка — CSS Custom Highlight API (`CSS.highlights`, `::highlight(va-value)`,
  `::highlight(va-picked)`): DOM описания не меняется. Нет API — подсветки нет.

## 3. Frontend: контекст picker'а (`components/Picker.tsx`)

- `PickerProvider` в `VacancyPage`; `usePicker()` → `null` вне карточки (экран сравнения).
- Состояние: карта текста описания и `mentions` (запрос `POST /extract` по тексту, кеш
  react-query по тексту); активный обработчик выбора (регистрирует редактор); подсветка
  наведения и черновика; редактируемое свойство (для отмены, §6).
- `PickableDescription` — обёртка описания: `mouseup` → выделение (`Selection`) или слово под
  курсором (`caretPositionFromPoint` / `caretRangeFromPoint`) → `onPick({text, start, end,
  word, shift})`; клики по ссылкам в режиме выбора не открывают их; прокрутка к первому
  вхождению черновика, если ни одно не видно.
- Значение по типу (§3): `pickValue(type, field, pick, extracted, current)` — чистая функция:
  `metadata[field]` из `/extract` по фрагменту, иначе разбор числа / сопоставление со
  справочником / фрагмент; списки — добавление без повторов.

## 4. Frontend: таблица свойств

- `Editor`: строка редактора `colSpan` на всю таблицу, подпись над ним; Ctrl+Enter / Esc —
  слушатель `window` (Esc пропускается, если у поля открыт список: `aria-expanded="true"`);
  подсказки на кнопках; picker и подсветка черновика — если есть контекст.
- Клик по значению → редактирование; наведение на строку → подсветка (если значение из
  текста / ручное).
- Навыки: строка поля (пометки, действия) + две строки групп; ключ редактирования
  `skills:required` / `skills:optional`. `SkillsGroupEditor`: строки группы, «перенести»,
  «+ навык», выделение → добавить/перенести, журнал выделения (что изменило прошлое
  выделение — для отката без Shift), пометка «упоминается и вне выделения» (`mentions` навыка
  вне выделенных фрагментов), фокус названия строки → выбор заполняет название.

## 5. Frontend: отмена (`lib/history.ts`)

- Хранилище модуля: `Map<vacancyId, {undo, redo}>`, шаг — `{field, before, after}`, состояние
  — `{manual: true, value} | {manual: false}`; до 100 шагов; `useSyncExternalStore`.
- `VacancyPage`: `setField`/`resetField` записывают шаг (до — из `manual_metadata` текущей
  карточки), `undo`/`redo` применяют состояние без записи шага, но через те же PATCH и
  предложение применить к позиции.
- Горячие клавиши — `window`, кроме фокуса в полях ввода и режима редактирования; кнопки у
  заголовка «Метаданные».

## 6. Прочее

- B43: `.vacancy-split { max-width: 1700px }`.
- `types.ts`: `ExtractOut`, `Mention`.

## Риски

- Позиции `mentions` считаются по тексту, собранному из DOM, а не по `description_text`:
  запрос `/extract` идёт по тексту карты (один на показанный вариант описания).
- `caretPositionFromPoint` нет в старых браузерах — фолбэк `caretRangeFromPoint`.

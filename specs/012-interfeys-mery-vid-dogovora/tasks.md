# Tasks: F9.3 — Интерфейс: меры, вид договора и показатель в таблице, выгрузке и форме

**Input**: Design documents from `/specs/012-interfeys-mery-vid-dogovora/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md),
[data-model.md](data-model.md), [contracts/api-additions.md](contracts/api-additions.md),
[contracts/measure-column-selection-rule.md](contracts/measure-column-selection-rule.md)

**Tests**: обязательны — `CLAUDE.md` требует зелёные `pytest`/`ruff` перед коммитом; readiness-
критерий 6 task-spec буквально требует теста на подмену объявления мер («не глазами»). Исключение —
чисто визуальные правки без отдельно вычленяемой логики (US1, US5 — см. их фазы): для них
тестового окружения React в проекте нет и не заводится этой задачей (research.md R5), проверка —
на приёмке по `quickstart.md`.

## Format: `[ID] [P?] [Story] Description`

- **[P]** — можно делать параллельно (разные файлы, нет зависимости от незавершённых задач)
- **[Story]** — US1…US5 соответствуют историям 1–5 `spec.md` один в один

---

## Phase 1: Setup

**Purpose**: зафиксировать зелёную базовую линию до правок (докера нет — venv)

- [X] T001 Прогнать `pytest -q`, `ruff check src tests`, `cd web && npm run build` — убедиться,
      что все три зелёные ДО начала правок (регрессионная база для сравнения). Результат: 540
      passed / ruff чист / vite build чист

---

## Phase 2: Foundational (блокирующие пререквизиты)

**Purpose**: расширить `/dictionaries` и `/batches/rows` — источник данных, общий для US2 (таблица)
и US3 (выгрузка); без него ни состав столбцов, ни сами значения новых мер недоступны ни экрану, ни
файлу

**⚠️ CRITICAL**: US2 и US3 не начинаются до завершения этой фазы (US1, US4, US5 от неё не зависят —
см. Dependencies)

- [X] T002 Расширить `plan_output_dictionaries()` в `src/app/planning/queries.py`: добавить ключ
      `contract_type` (добавить `PlanContractType` в `_PLAN_DICTIONARY_MODELS` — та же форма
      `code`/`name`/`is_active`, что у трёх существующих); добавить ключ `measure` (новый запрос
      `dict_plan_measure`: `code`/`name`/`unit`/`is_additive`/`is_active`, результат отсортирован по
      `measures.MEASURE_CODES`, не по алфавиту `code` — research.md R2); добавить ключ
      `indicator_measure` (запрос `plan_indicator_measure`, сгруппировать по `indicator_code` →
      список `{"indicator_code", "measure_codes"}`, `measure_codes` в том же порядке
      `MEASURE_CODES` — research.md R1/R2, data-model.md §1)
- [X] T003 Расширить `_batch_rows_statement`/`fetch_batch_rows`/`batch_row_to_jsonable` в
      `src/app/planning/queries.py`: добавить `PlanOutputFact.revenue`, `.margin`,
      `.turnover_months` в SELECT и в возвращаемый словарь той же сериализацией, что уже применена
      к `mass_g` (`Decimal → str`, `None` остаётся `None`, без изменений существующего кода
      сериализации — data-model.md §2)
- [X] T004 [P] Тесты для T002 в `tests/test_plan_output_dictionaries.py`: ответ содержит `measure`
      (4 записи, порядок `mass_g, revenue, margin, turnover_months`, поля `unit`/`is_additive`
      совпадают со снимком `docs/consumer-guide.md` §2.1); `indicator_measure` (4 записи: «План
      выпуска»→`[mass_g]`, «План остатков»→`[mass_g]`, «План оборачиваемости»→`[turnover_months]`,
      «План продаж»→`[mass_g, revenue, margin]`); `contract_type` (2 записи: «С покупателем», «С
      давальцем»); все три ключа — без токена по-прежнему `401` (существующий гард не сломан).
      5/5 зелёных
- [X] T005 [P] Тесты для T003 в `tests/test_plan_output_batches.py` (`/batches/rows`): для версии
      «Плана продаж» (использовать существующую фикстуру плоской раскладки F9.2 или завести версию
      через `/load`) — `revenue`/`margin`/`turnover_months` присутствуют и не `null` там, где
      источник их указал, `null` — где нет (Р6); для существующей версии «Плана выпуска» —
      `revenue`/`margin`/`turnover_months` присутствуют как `null` во всех строках, `mass_g`
      сериализуется как раньше (регрессия SC-008 в части ответа API)

**Checkpoint**: `/dictionaries` отдаёт три новых ключа, `/batches/rows` отдаёт все четыре меры —
US2 и US3 могут начинаться

---

## Phase 3: User Story 1 — Загрузить план любого из четырёх показателей со страницы (Priority: P1) 🎯 MVP

**Goal**: селектор показателя в форме загрузки, значение уходит в `/load` и в `/template`

**Independent Test**: со страницы выбрать показатель, отличный от дефолтного, приложить файл этого
показателя, отправить — версия появляется с верным показателем, без обращений к API в обход
страницы; кнопка «Скачать шаблон» учитывает выбранный показатель

**Тесты**: нет автоматических — `/load` и `/template` УЖЕ принимают параметр `indicator` (F9.2, не
меняется этой задачей); единственное изменение — SPA передаёт значение из формы, что является чисто
интерактивной правкой без отдельно вычленяемой логики (React-тестового окружения в проекте нет,
research.md R5). Проверяется на приёмке (`quickstart.md`, пп. 1–2).

### Implementation for User Story 1

- [X] T006 [US1] В `web/src/api.ts`: `LoadPlanOutputParams` — добавить `indicator: string`;
      `loadPlanOutput` — `form.set("indicator", params.indicator)`; `downloadPlanTemplate` —
      добавить обязательный второй параметр `indicator: string`, `p.set("indicator", indicator)`
      (data-model.md §8)
- [X] T007 [US1] В `web/src/pages/PlanLoadPage.tsx`: `FormState.indicator: string`; константа
      `DEFAULT_INDICATOR_CODE = "План выпуска"` (тот же приём, что `DEFAULT_PLAN_KIND_CODE`);
      при загрузке `dictionaries` выставлять `form.indicator` на первое активное значение с этим
      кодом (фолбэк — первое активное, как у вида плана); добавить `Select` «Показатель» из
      `dictionaries.indicator` рядом с существующими полями формы; передать `form.indicator` в
      `loadPlanOutput(...)` и в `handleDownloadTemplate` → `downloadPlanTemplate(form.planKind,
      form.indicator)`

**Checkpoint**: US1 самостоятельно работает — любой из четырёх показателей грузится и его шаблон
скачивается со страницы

---

## Phase 4: User Story 2 — Увидеть все меры и вид договора версии в таблице (Priority: P1)

**Goal**: таблица «Загруженные планы» показывает вид договора и колонки мер, зависящие от
показателя отобранных версий; карточка сводки версии называет её показатель

**Independent Test**: открыть версию плана продаж на странице просмотра — видны масса, выручка,
маржа, вид договора; две строки, различающиеся только видом договора, различимы; версия
оборачиваемости показывает заполненную колонку месяцев, а не пустую колонку массы; карточка версии
называет показатель

### Tests for User Story 2

- [X] T008 [US2] Тест в `tests/test_plan_output_batches.py` (`/batches`): для обычных версий —
      `indicator_codes`/`indicator_names` содержат ровно один элемент, совпадающий с показателем её
      строк; сконструировать (вставкой строк напрямую в тестовую БД, не через API — штатная запись
      такого не допускает) версию, несущую строки ДВУХ разных показателей → оба кода/имени
      присутствуют в массиве, порядок детерминирован, ни один код не «первый попавшийся и
      единственный» (FR-020/REQ-7)
- [X] T009 [P] [US2] Создать `web/src/planColumns.test.ts` (`node --test`, без новых пакетов —
      research.md R5): `measureColumnsForIndicators` — один показатель «План продаж» (объявлено
      `[mass_g, revenue, margin]`) → результат ровно эти три в порядке `measures` на входе; ПОДМЕНА
      `indicatorMeasures` (гипотетически «План остатков» дополнительно объявляет `revenue`) → для
      «Плана остатков» результат становится `[mass_g, revenue]` — доказывает, что состав идёт из
      данных, а не из проверки имени показателя (readiness-критерий 6, INV-1
      `measure-column-selection-rule.md`); смешанный набор из двух РАЗНЫХ показателей → результат
      равен ВСЕМ элементам `measures` целиком, в их порядке (INV-2); показатель без единой
      объявленной меры → пустой результат, не все четыре по умолчанию (INV-4); `formatMeasureValue`
      — `null`/`undefined` → `""`; числовая строка → с разделителем разрядов и 2 знаками

### Implementation for User Story 2

- [X] T010 [US2] Добавить `batch_indicators(session, batch_ids)` в `src/app/planning/queries.py`:
      один запрос `SELECT DISTINCT load_batch_id, indicator_code FROM plan_output_fact JOIN
      dict_plan_indicator ...` для всех `batch_ids` сразу → `dict[int, list[tuple[code, name]]]`
      (research.md R3, data-model.md §7); НЕ кидает исключение при более чем одном значении на
      батч (в отличие от `reconciliation._batch_indicator`) — представление обязано это пережить
- [X] T011 [US2] Расширить `batch_summary_to_jsonable(batch, indicators)` в
      `src/app/planning/queries.py`: новый параметр `indicators: list[tuple[str, str]]`,
      добавить в результат `indicator_codes`/`indicator_names` (параллельные списки, data-model.md
      §3)
- [X] T012 [US2] В `src/app/routers/plan_output.py` (`get_load_batches`): после
      `latest_load_batches(...)` вызвать `queries.batch_indicators(session, [b.id for b in
      batches])`, передать соответствующий список в `batch_summary_to_jsonable(b, indicators.get(
      b.id, []))` для каждой версии
- [X] T013 [US2] Создать `web/src/planColumns.ts`: типы `MeasureDictItem`,
      `IndicatorMeasureDictItem`; `measureColumnsForIndicators(measures, indicatorMeasures,
      indicatorCodes)` (правило Р2/Р4, `contracts/measure-column-selection-rule.md`);
      `formatMeasureValue(value)` (разделитель разрядов + 2 знака, `null`/`undefined` → `""`,
      research.md R7)
- [X] T014 [US2] В `web/src/api.ts`: `PlanDictionaries` — добавить `measure:
      MeasureDictItem[]`, `indicator_measure: IndicatorMeasureDictItem[]`, `contract_type:
      PlanDictItem[]`; `PlanRow` — добавить `revenue: string | null`, `margin: string | null`,
      `turnover_months: string | null`, исправить `mass_g: string` → `mass_g: string | null`
      (data-model.md §8); `BatchSummary` — добавить `indicator_codes: string[]`,
      `indicator_names: string[]`
- [X] T015 [US2] В `web/src/pages/PlansPage.tsx`: `BatchSummaryCard` — показать
      `batch.indicator_names.join(", ")` (FR-019/US2 сценарий 5); таблицу строк перестроить —
      фиксированные измерения без изменений + колонка «Вид договора» БЕЗУСЛОВНО (рендерить
      `row.contract_type_code` как есть, R10) + динамические колонки мер, вычисленные
      `measureColumnsForIndicators(dictionaries?.measure ?? [], dictionaries?.indicator_measure ??
      [], (batches ?? []).flatMap(b => b.indicator_codes))`; ячейка меры — `formatMeasureValue(
      row[column.code])`; убрать хардкод колонки «Масса, г» (она становится частным случаем
      динамического списка, когда единственный показатель — «План выпуска»/«План остатков»)

**Checkpoint**: US1 и US2 вместе работают — таблица показывает все меры и вид договора, карточки
называют показатель

---

## Phase 5: User Story 3 — Скачать файл с теми же данными, что видны на экране (Priority: P1)

**Goal**: выгрузка несёт вид договора и меры показателя(-ей), число строк совпадает с `total`,
имя файла отражает содержимое

**Independent Test**: скачать файл по версии плана продаж — шапка содержит «Вид договора» и меры,
число строк данных равно `total` со страницы, пустая мера — пустая ячейка, имя файла называет
показатель, а не всегда «план выпуска»

### Tests for User Story 3

- [X] T016 [P] [US3] Создать `tests/unit/test_planning_queries.py`: unit-тест
      `select_measure_columns` — один показатель (снимок «Плана остатков»: объявлено `[mass_g]`) →
      результат `[mass_g]`; ПОДМЕНА снимка `indicator_measures` (гипотетически «План остатков»
      дополнительно объявляет `turnover_months`) → результат `[mass_g, turnover_months]` —
      доказывает состав из данных (readiness-критерий 6, серверная половина, зеркало T009);
      несколько разных показателей → все элементы `measures` целиком; результат отсортирован по
      входному порядку `measures`, а не по порядку `measure_codes` внутри `indicator_measures`
      (INV-2 контракта)
- [X] T017 [US3] Интеграционные тесты в `tests/test_plan_output_batches.py`
      (`/batches/export`): выгрузка одной версии «Плана продаж» → шапка содержит «Вид договора» и
      РОВНО три колонки мер (`mass_g`/`revenue`/`margin`, без `turnover_months`), строки с разным
      видом договора при одинаковых прочих измерениях различимы построчно, пустая мера — пустая
      ячейка (не `0`); выгрузка ДВУХ версий разных показателей (например, «План выпуска» +
      «План продаж») → шапка содержит ВСЕ четыре меры; число строк листа равно `total`, которое
      `/batches/rows` отдал бы для тех же `batch_ids`/фильтров; имя файла — `plan-prodazhi-<
      дата>.xlsx` для одного показателя «План продаж», `plan-<дата>.xlsx` для смешанной выборки;
      регрессия — выгрузка версии «Плана выпуска» без нового содержимого по-прежнему содержит
      прежние столбцы (Версия…Аналитическая группа) плюс новые, старые не переименованы (readiness
      пункт 8)

### Implementation for User Story 3

- [X] T018 [US3] Добавить `select_measure_columns(measures, indicator_measures, indicator_codes)`
      в `src/app/planning/queries.py`: чистая функция без БД, правило Р2/Р4 —
      `contracts/measure-column-selection-rule.md` (data-model.md §7)
- [X] T019 [US3] Расширить `build_batches_workbook` в `src/app/planning/export.py`: новый параметр
      `measure_columns: list[dict[str, str]]` (код+имя, уже отобранные и упорядоченные вызывающим);
      добавить колонку «Вид договора» В ШАПКУ БЕЗУСЛОВНО (после «Аналитическая группа», значение —
      `row["contract_type_code"]` как есть, R10) и по одной колонке на каждый элемент
      `measure_columns` (заголовок — `column["name"]`, значение — `_cell_value(row,
      column["code"])`, пустая мера остаётся пустой ячейкой через существующую обработку `None`);
      добавить `number_format = "#,##0.00"` для каждой ячейки меры, включая существующую `mass_g`
      (R8)
- [X] T020 [US3] В `src/app/routers/plan_output.py` (`export_batches`): после `fetch_batch_rows(...)`
      — вызвать `plan_output_dictionaries(session)`, вычислить `indicator_codes = sorted({r[
      "indicator_code"] for r in rows})`, `columns = select_measure_columns(dictionaries["measure"],
      dictionaries["indicator_measure"], indicator_codes)`, передать в
      `build_batches_workbook(rows, measure_columns=columns)`; имя файла — если
      `len(indicator_codes) == 1` и код есть в `_INDICATOR_FILENAME_SLUGS` →
      `f"plan-{_INDICATOR_FILENAME_SLUGS[indicator_codes[0]]}-{date.today().isoformat()}.xlsx"`,
      иначе `f"plan-{date.today().isoformat()}.xlsx"` (заменяет текущий хардкод
      `plan-vypuska-...`, research.md R6)

**Checkpoint**: US1/US2/US3 вместе — MVP этапа: показатель загружается, виден на экране полностью,
скачивается тем же составом

---

## Phase 6: User Story 4 — Узнать из сводки, что произошло при загрузке (Priority: P2)

**Goal**: сводка после загрузки называет показатель, факт пропуска преамбулы и число строк с
отрицательной маржой (когда > 0)

**Independent Test**: загрузить файл с преамбулой и отрицательной маржой (синтетический) —
сводка называет показатель, отмечает пропуск преамбулы, показывает число строк с отрицательной
маржой; при отсутствии таких строк счётчик не показывается вовсе

### Tests for User Story 4

- [X] T021 [P] [US4] Объединён с T022: `write_plan_version` требует БД-сессии, поэтому проверка
      «`LoadResult.negative_margin_rows` = `WritePayload.negative_margin_rows`» сделана на уровне
      интеграционного теста `/load` (T022), а не отдельным unit-тестом — он и есть единственный
      реальный вызывающий код `write_plan_version` в проекте, изолированный unit-тест дал бы то же
      покрытие вторым способом
- [X] T022 [US4] Тест в `tests/test_plan_output_load.py` (`POST /load`): ответ содержит `indicator`
      (совпадает с параметром запроса, включая случай дефолта «План выпуска» без явного параметра);
      `skipped_preamble` — пустой список для файла без преамбулы, непустой для блочного файла с
      титульной строкой; `negative_margin_rows` — `0` для файла без отрицательной маржи, точное
      число для синтетического файла плана продаж с отрицательной маржой (переиспользовать/расширить
      фикстуру F9.2 `sales_fixture_cells`)

### Implementation for User Story 4

- [X] T023 [US4] Добавить `negative_margin_rows: int = 0` в `LoadResult`
      (`src/app/planning/writer.py`); в `write_plan_version` передать
      `negative_margin_rows=payload.negative_margin_rows` при построении итогового `LoadResult`
      (data-model.md §5)
- [X] T024 [US4] В `src/app/routers/plan_output.py` (`load_plan_output`): добавить в тело ответа
      `"indicator": indicator` (уже существующий параметр функции), `"skipped_preamble":
      list(meta.skipped_preamble)`, `"negative_margin_rows": result.negative_margin_rows`
      (существующие лог-вызовы для обоих фактов не убирать — аудит остаётся в логе ДОПОЛНИТЕЛЬНО к
      телу ответа, AR-6)
- [X] T025 [US4] В `web/src/api.ts`: `PlanLoadResult` — добавить `indicator: string`,
      `skipped_preamble: string[]`, `negative_margin_rows: number`
- [X] T026 [US4] В `web/src/pages/PlanLoadPage.tsx` (панель «Версия загружена»): добавить строку с
      `loadResult.indicator`; если `loadResult.skipped_preamble.length > 0` — строку о пропуске
      преамбулы; если `loadResult.negative_margin_rows > 0` — строку с числом строк отрицательной
      маржи (при `0` — не показывать вовсе, FR-015)

**Checkpoint**: US1…US4 вместе — оператор видит результат своей загрузки полностью, не заглядывая в
служебный журнал

---

## Phase 7: User Story 5 — Не путать расхождения разных мер в отчёте сверки (Priority: P3)

**Goal**: отчёт сверки показывает, какой меры касается каждое расхождение

**Independent Test**: спровоцировать сверку с расхождениями по двум разным мерам одной строки плана
продаж — в отчёте расхождения различимы по мере

**Тесты**: нет отдельных — поле `RowDiscrepancy.measure_code` уже существует и сериализуется на
бэкенде (F9.2, `reconciliation.py`, AR-7, не меняется этой задачей); правка — только видимость на
экране, без отдельно вычленяемой логики (аналогично US1, research.md R5). Проверяется на приёмке.

### Implementation for User Story 5

- [X] T027 [US5] В `web/src/api.ts`: `RowDiscrepancy` — добавить `measure_code: string`
- [X] T028 [US5] В `web/src/pages/PlanLoadPage.tsx` (`ReconcileReportView`/таблица построчных
      расхождений): добавить колонку «Мера» — значение `dictionaries.measure.find(m => m.code ===
      d.measure_code)?.name ?? d.measure_code` (название из уже загруженного справочника, R9; код —
      надёжный фолбэк, если справочник почему-то не содержит меру)

**Checkpoint**: все пять пользовательских историй работают независимо и совместно

---

## Phase 8: Polish — финальные проверки и гейты

- [X] T029 Финальный прогон: `pytest -q` (562 passed), `ruff check src tests` (чист),
      `cd web && npm run build` (чист), `node --test web/src/planColumns.test.ts` (8 passed) —
      все зелёные (`quickstart.md`)
- [X] T030 `/speckit-verify` (Opus) — вердикт **PASS**. Трасса FR-001…FR-020 построена; 12 REQ
      доказаны запускаемыми тестами полностью, 7 — доказаны на бэкенде и не покрыты в UI-слое
      (отсутствие React-тестового харнесса — свойство проекта, не регрессия). Находки: З-2 (лист
      выгрузки всегда «План выпуска») и З-3 (`node --test` без npm-скрипта) устранены сразу же
      (`export.py` `sheet_title`, `web/package.json` `"test"`, +2 теста, 564 pytest после правки).
      Остальные находки — не блокеры, задокументированы в `quickstart.md`
- [X] T031 `/speckit-review` (Opus) — вердикт **готово к MR, must-fix нет**. 6 should-fix + 10 nit;
      исправлены сразу: S1 (`export.py::_cell_value` — `KeyError`→500 при мере вне перечня строки,
      теперь `.get`), S2 (имя листа — тот же guard по `_INDICATOR_FILENAME_SLUGS`, что и имя файла,
      иначе `ValueError` openpyxl на спецсимволах в названии показателя), S4 (пустой показатель на
      форме — ошибка поля, не сырой 422), S6 (детерминированный `ORDER BY` для мер/объявлений вне
      канона), N1/N2/N4/N6/N7/N8/N9 (см. diff). Добавлен `tests/unit/test_planning_export.py`
      (3 теста на S1-регрессию). Не исправлено осознанно: S5 (лишний round-trip словарей на
      экспорте — реальная стоимость на ~10-строчных справочниках пренебрежима), S3-«правильный»
      вариант (frontend-стадия CI/апгрейд Node в Dockerfile — вне границ `[=]`-задачи и явного
      запрета трогать `.gitlab-ci.yml`), N3/N10 (задокументированы как INV-5/явное отступление в
      contracts/measure-column-selection-rule.md, а не код). Финал: 567 pytest / ruff чист /
      `npm run build` чист / `npm test` 8/8
- [ ] T032 Приёмка на боевом контуре планирующим контуром — восемь пунктов `quickstart.md`
      (реальные файлы `U:\ФинПланГод26_*.xlsx`, все четыре показателя через страницу)
- [ ] T033 Коммит и push в `origin/main` (по явному запросу пользователя; в staging — только файлы
      этой задачи)

---

## Dependencies

```text
Phase 1 (T001)
   ↓
Phase 2 (T002…T005)   ← блокирует US2 и US3 (общий снимок /dictionaries + /batches/rows)
   │
   ├── Phase 3 US1 (T006…T007)   НЕ зависит от Phase 2 — /load и /template уже принимают
   │                              indicator (F9.2); можно делать ПАРАЛЛЕЛЬНО с Phase 2/до неё
   │
   ├── Phase 4 US2 (T008…T015)   зависит от Phase 2 (measure/indicator_measure/меры в rows)
   │
   ├── Phase 5 US3 (T016…T020)   зависит от Phase 2 (те же данные для выгрузки); НЕ зависит от
   │                              US2 (Python-реализация правила в queries.py — своя, T018/T013
   │                              дублируют АЛГОРИТМ, не код, research.md R4) — можно параллельно
   │                              с Phase 4
   │
   ├── Phase 6 US4 (T021…T026)   не зависит от Phase 2/US2/US3 — трогает только writer.py и
   │                              /load; можно в любой момент после Phase 1
   │
   └── Phase 7 US5 (T027…T028)   не зависит ни от чего, кроме уже развёрнутого F9.2
                                  (measure_code в ответе сверки существует)
   ↓ (все нужные истории готовы)
Phase 8 (T029…T033)
```

**Внутри фаз**: T002/T003 — один файл (`queries.py`), последовательно. T010/T011 — тоже
`queries.py`, после T002/T003 (используют уже расширенный `plan_output_dictionaries`,
хотя технически независимы по функциям — оставлены последовательными ради меньшего числа
одновременных правок одного файла). T018 (`queries.py`) можно делать параллельно с T010/T011,
если ведутся разными участниками — разные функции, один файл. T012/T020/T024 — один файл
(`routers/plan_output.py`), затрагивают РАЗНЫЕ эндпоинты — можно параллельно между историями, но
последовательно если один исполнитель. T014/T025/T027 — один файл (`web/src/api.ts`) — при
последовательном выполнении фаз естественно не конфликтуют.

## Implementation Strategy

**MVP этапа** = Phase 2 + Phase 3 (US1) + Phase 4 (US2) + Phase 5 (US3): все четыре показателя
грузятся со страницы, видны на экране полностью (меры + вид договора), скачиваются тем же
составом — это закрывает главный дефект task-spec («три из четырёх показателей недостижимы через
интерфейс», «выручка и маржа не видны», «выгрузка теряет измерение»).

**Полный объём** добавляет US4 (сводка загрузки — иначе оператору по-прежнему нужен доступ к
служебному журналу для двух фактов из трёх) и US5 (наименьший приоритет — отчёт сверки и так
показывает расхождения, просто без метки меры).

**Порядок, который стоит соблюдать**: Phase 2 — раньше US2 и US3 (общий источник данных); US1/US4/
US5 не имеют реальных зависимостей и могут делаться в любом порядке относительно остального, в т.ч.
раньше Phase 2 — это явно вынесено в Dependencies, чтобы не создавать искусственную
последовательность там, где её нет.

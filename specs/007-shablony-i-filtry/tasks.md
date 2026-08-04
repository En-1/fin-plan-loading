# Tasks: Шаблоны загрузки и фильтры просмотра

**Input**: Design documents from `specs/007-shablony-i-filtry/`

**Prerequisites**: plan.md, spec.md, research.md, data-model.md, contracts/*, quickstart.md

**Tests**: backend — pytest обязателен, включая round-trip тест шаблона (генератор → парсер).
Автотесты фронтенда не вводятся (тот же подход, что F7/F7.1) — `npm run build` + ручной сценарий.

**Organization**: Foundational (backend: шаблон + фильтры + join показателя + export) → US1
(P1, шаблон на форме загрузки) → US2 (P2, фильтры просмотра) → US3 (P3, дата без времени +
колонки таблицы) → Polish.

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: backend-инфраструктура для всех трёх историй — без неё ни одна не заработает.

**⚠️ CRITICAL**: истории US1–US3 не начинать до завершения этой фазы.

- [X] T001 [P] Новый модуль `src/app/planning/template.py`: `build_plan_template(plan_kind,
      directions, analytic_groups) -> bytes` на `openpyxl`. Годовой — блок на направление
      (заголовок: направление + 12 месяцев; строки — группы; пустая строка-разделитель между
      блоками — обязательна для парсера); Оперативный — один блок без направления. Список
      месяцев — из `layouts.MONTHS`, упорядочен по номеру. Без FastAPI/SQLAlchemy
      (`contracts/template-endpoint-v1.md`, `research.md` R1/R2).
- [X] T002 Добавить `GET /template` в `src/app/routers/plan_output.py`: параметр `plan_kind`
      (тот же `PlanKindParam`), переиспользует `plan_output_dictionaries()` (`research.md` R5),
      фильтрует активные значения и исключает сентинел «Итого» из направлений, вызывает T001,
      возвращает `Response` с `Content-Disposition` (транслитерированное имя файла — одна кнопка
      на форме, `research.md` R4).
- [X] T003 [P] Добавить `tests/test_plan_output_template.py`: **round-trip** — сгенерировать
      шаблон на фикстурных справочниках (`seed_dictionaries`), заполнить пустые ячейки массой,
      прогнать через `parse_plan_output` с тем же `plan_kind`/годом, убедиться, что нет
      `ParsingError` и что измерения строк совпадают со справочниками; структура (число
      блоков/строк = число активных направлений/групп; сентинел «Итого» отсутствует в годовом
      шаблоне); 422 на некорректный `plan_kind`; 401 без токена; пустые справочники → 200 без
      строк данных. Зависит от T002.
- [X] T004 [P] В `src/app/planning/queries.py`: `latest_load_batches` получает опциональные
      `plan_kind`/`indicator_code` (`EXISTS`-подзапрос для показателя — `research.md` R6, прямой
      `WHERE` для вида плана); `_batch_rows_statement` получает `join` к `PlanIndicator` →
      `indicator_name` (по образцу `analytic_group_name`, `research.md` R8) и опциональные
      `WHERE` по `plan_kind_code`/`indicator_code`; `count_batch_rows`/`fetch_batch_rows`
      принимают те же опциональные фильтры и передают их в статемент.
- [X] T005 В `src/app/routers/plan_output.py`: `/batches`, `/batches/rows`, `/batches/export`
      получают опциональные query-параметры `plan_kind`/`indicator_code`, передают их в функции
      T004 (`contracts/batches-filters-v1.md`). Зависит от T004.
- [X] T006 В `src/app/planning/export.py`: добавить колонку «Показатель» (после «Период», перед
      «Вид плана» — `data-model.md` §3); для колонки «Дата загрузки» писать
      `row["loaded_at"].date()` (не `datetime`) и выставлять `cell.number_format = "yyyy-mm-dd"`
      (`research.md` R9); состав и порядок остальных колонок — без изменений (код группы
      остаётся).
- [X] T007 Расширить `tests/test_plan_output_batches.py`: фильтр `plan_kind` на `/batches`
      (резолв только подходящих версий; «последние N» — среди подходящих, не всех — FR-008);
      фильтр `indicator_code` через `EXISTS`; `indicator_name` в ответе `/batches/rows`; фильтры
      одинаково применяются к `rows` и `export`; `export` содержит колонку «Показатель» и дату
      без времени (проверка по `numFmtId`/`formatCode` через `openpyxl.load_workbook` и по
      значению ячейки — без дробной части). Зависит от T005, T006.
- [X] T008 [P] В `web/src/api.ts`: `downloadPlanTemplate(planKind)` (fetch → Blob, по образцу
      `downloadBatchesExport`); добавить `indicator_name` в тип `PlanRow`; `getLoadBatches`,
      `getBatchRows`, `downloadBatchesExport` принимают опциональные `{ planKind?, indicatorCode?
      }` и добавляют их в query-строку, если заданы.

**Checkpoint**: `GET /template` отдаёт валидный round-trip-совместимый файл (T001–T003 покрыты
pytest); `/batches*` принимают фильтры и отдают `indicator_name` (T004–T007 покрыты pytest);
`api.ts` готов к использованию историями US1–US3.

---

## Phase 3: User Story 1 - Скачать шаблон и загрузить план без ошибок подписи (Priority: P1) 🎯 MVP

**Goal**: кнопка «Скачать шаблон» на форме загрузки; вид плана по умолчанию — «Оперативный».

**Independent Test**: скачать шаблон для годового и оперативного вида плана, заполнить массой,
загрузить обратно — без отказа по подписи измерения (`quickstart.md`, сценарий 5.1).

### Implementation for User Story 1

- [X] T009 [US1] В `web/src/pages/PlanLoadPage.tsx`: кнопка «Скачать шаблон» рядом с формой,
      вызывает `downloadPlanTemplate(form.planKind)`; индикатор ожидания на кнопке на время
      скачивания (FR-001, FR-002, FR-003, FR-004).
- [X] T010 [US1] В `web/src/pages/PlanLoadPage.tsx`: значение `planKind` по умолчанию — активная
      запись справочника с `code === "Оперативный"` (не первая по `code`, как было в F7); если
      такой записи нет — оставить прежний фолбэк (первое активное значение) (FR-005).

**Checkpoint**: US1 работает самостоятельно — шаблон скачивается и грузится без отказа
(`quickstart.md`, сценарий 5.1).

---

## Phase 4: User Story 2 - Найти нужные версии по показателю и виду плана (Priority: P2)

**Goal**: фильтры «Вид плана»/«Показатель» на странице «Загруженные планы», учитываются при
отборе последних N версий, при пагинации строк и при скачивании.

**Independent Test**: выбрать фильтр вида плана — сводки, таблица и файл сужаются до этого вида;
«последние N» считаются среди подходящих версий (`quickstart.md`, сценарий 5.2).

### Implementation for User Story 2

- [X] T011 [US2] В `web/src/pages/PlansPage.tsx`: подключить `getPlanDictionaries()` для списков
      фильтров; состояние `planKindFilter`/`indicatorFilter` (по умолчанию `""` = без ограничения,
      FR-007).
- [X] T012 [US2] В `web/src/pages/PlansPage.tsx`: `Select` «Вид плана» и `Select` «Показатель»
      (с опцией «Все»); включить оба фильтра в зависимости эффекта резолва `/batches` (наравне с
      `versionCount`), сброс `offset` при смене любого из них (FR-006, FR-008, FR-009).
- [X] T013 [US2] В `web/src/pages/PlansPage.tsx`: передать те же значения фильтров в
      `getBatchRows` (при переключении страницы) и в `downloadBatchesExport` (кнопка «Скачать») —
      инвариант «показанное == скачанное» расширен на фильтры, не только на `batchIds` (FR-010,
      `data-model.md` §5). Зависит от T011, T012.

**Checkpoint**: US1 и US2 работают вместе — фильтры сужают показ и выгрузку согласованно
(`quickstart.md`, сценарий 5.2).

---

## Phase 5: User Story 3 - Различать даты загрузки без визуального шума времени (Priority: P3)

**Goal**: колонка «Дата загрузки» в таблице — без времени; колонка «Показатель» показана; код
группы убран из ячейки; сводка по версии — с полным временем.

**Independent Test**: таблица показывает только дату во всех строках; сводка по версии — с
точным временем; файл выгрузки — дата без времени даже после смены формата ячейки
(`quickstart.md`, сценарий 5.3).

### Implementation for User Story 3

- [X] T014 [US3] В `web/src/pages/PlansPage.tsx`: колонка «Дата загрузки» таблицы — хелпер
      `formatDateOnly(iso)` (первые 10 символов ISO-строки); `BatchSummaryCard` — без изменений
      (полное `loaded_at`, FR-013, FR-014).
- [X] T015 [US3] В `web/src/pages/PlansPage.tsx`: добавить колонку «Показатель»
      (`row.indicator_name`); в ячейке аналитической группы показывать только
      `row.analytic_group_name`, без кода (FR-011, FR-012).

**Checkpoint**: все три истории работают вместе — полный сценарий проверен вручную
(`quickstart.md`, сценарий 5.3).

---

## Final Phase: Polish & Cross-Cutting Concerns

- [X] T016 [P] Backend: `ruff check src tests` и `pytest -q` зелёные на всём наборе.
- [X] T017 Frontend: `cd web && npm run build` проходит без ошибок.
- [X] T018 Вручную пройти сценарии `quickstart.md` §5 (US1–US3, 401) в браузере перед
      `/speckit-verify`.

---

## Dependencies & Execution Order

### Phase Dependencies

- **Foundational (Phase 2)**: без зависимостей на другие фазы — блокирует ВСЕ истории.
- **US1 (Phase 3)**: зависит от Foundational (T002, T008); MVP-срез.
- **US2 (Phase 4)**: зависит от Foundational (T005, T008) и от компонента `PlansPage.tsx` из
  F7.1 (уже реализован) — расширяет его.
- **US3 (Phase 5)**: зависит от Foundational (T004 — `indicator_name`) и того же компонента.
- **Polish**: после того как желаемые истории реализованы.

### Parallel Opportunities

- T001, T004, T008 — разные файлы, параллельно (T002 зависит от T001, T005 — от T004, T006 —
  независим от T004/T005 но тот же файл `export.py`, что T007 тестирует — последовательно).
- T016 (backend) не зависит от T017 (frontend) — параллельно.

---

## Implementation Strategy

### MVP First (User Story 1)

1. Phase 2: Foundational.
2. Phase 3: User Story 1 — шаблон + вид плана по умолчанию.
3. **Проверить**: `quickstart.md` сценарий 5.1 — шаблон скачивается и грузится без отказа.

### Incremental Delivery

1. Foundational → Foundation ready.
2. + US1 → шаблон работает (MVP).
3. + US2 → фильтры сужают показ/выгрузку согласованно.
4. + US3 → таблица читаема (дата без шума, показатель виден, код группы убран с экрана).
5. Polish → линтер/тесты/сборка зелёные, ручной прогон пройден → `/speckit-verify`.

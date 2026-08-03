# Tasks: Просмотр и выгрузка загруженных планов

**Input**: Design documents from `specs/006-prosmotr-vygruzka-planov/`

**Prerequisites**: plan.md, spec.md, research.md, data-model.md, contracts/*, quickstart.md

**Tests**: backend-тест на все три новых GET — обязателен. Автоматические тесты фронтенда не
вводятся в этом этапе (тот же подход, что F7 — `research.md` 005, R2) — проверка фронтенда —
`npm run build` + ручной сценарий по `quickstart.md`.

**Organization**: задачи сгруппированы по историям из `spec.md` (US1 P1, US2 P2, US3 P3). Все три
истории работают над ОДНОЙ страницей (`PlansPage.tsx`) слоями — сначала просмотр, потом скачивание,
потом пагинация большого объёма.

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: общая инфраструктура — три новых backend-эндпоинта и клиентская обвязка, без которых
ни один пользовательский сценарий не заработает.

**⚠️ CRITICAL**: истории US1–US3 не начинать до завершения этой фазы.

- [X] T001 [P] Добавить `latest_load_batches(session, limit)` в `src/app/planning/queries.py`:
      `SELECT` из `LoadBatch`, `ORDER BY loaded_at DESC, id DESC` (тай-брейк как в
      `current_plan_statement`), `LIMIT limit`.
- [X] T002 Добавить в `src/app/planning/queries.py` запрос строк по закреплённым `batch_ids`:
      join `PlanOutputFact` + `LoadBatch` (для `loaded_at` в каждой строке) + `AnalyticGroup` (для
      `analytic_group_name`), фильтр `load_batch_id IN batch_ids`, сортировка `load_batch_id DESC,
      period ASC, direction_code ASC, analytic_group_code ASC` (`data-model.md` §1). Плюс
      подсчёт `total` (сумма строк всех `batch_ids`, не только страницы). Зависит от T001 (общий
      файл, не блокирует по логике).
- [X] T003 [P] Новый модуль `src/app/planning/export.py`: чистая функция
      `build_batches_workbook(rows: list[dict]) -> bytes` на `openpyxl` (уже зависимость, F3) —
      один лист, русские заголовки колонок, БЕЗ колонки показателя (`research.md` R3), масса —
      числовая ячейка. Без импорта FastAPI/SQLAlchemy.
- [X] T004 Добавить три маршрута в `src/app/routers/plan_output.py`: `GET /batches` (валидация
      `limit ∈ {1,2,3}`, вызывает T001), `GET /batches/rows` (валидация `batch_ids` — 1–3 int,
      `limit`/`offset`; 404 если `id` не найден; вызывает T002), `GET /batches/export` (та же
      валидация `batch_ids`, вызывает T002 без пагинации + T003, возвращает `Response` с
      `Content-Type`/`Content-Disposition` по контракту `contracts/batches-export-endpoint-v1.md`).
      Зависит от T001–T003.
- [X] T005 Добавить `tests/test_plan_output_batches.py`: резолв `limit` по умолчанию/2/3/меньше
      доступного; пагинация+join (`analytic_group_name`, `total` = сумма `row_count`); 404 на
      несуществующий `batch_id`; 422 на некорректные `limit`/`batch_ids`; `export` — распарсить
      ответ обратно через `openpyxl.load_workbook` и проверить число строк и отсутствие колонки
      показателя. По образцу фикстур `planning_client`/`auth_headers` (`tests/conftest.py`).
      Зависит от T004.
- [X] T006 [P] Добавить в `web/src/api.ts`: типы `BatchSummary`/`PlanRow`/`BatchRowsPage` и функции
      `getLoadBatches(limit)`, `getBatchRows(batchIds, limit, offset)`,
      `downloadBatchesExport(batchIds)` (fetch с `Authorization` → `Blob` → object URL → триггер
      скачивания через временный `<a>`, НЕ статическая ссылка — та не понесёт JWT).
- [X] T007 Зарегистрировать раздел в `web/src/App.tsx`: запись `{ path: "/plans", label:
      "Загруженные планы", element: <PlansPage /> }` в `NAV`; создать `web/src/pages/PlansPage.tsx`
      с компонентом-заглушкой, чтобы `npm run build` проходил уже на этом шаге. Зависит от T006.

**Checkpoint**: три новых GET покрыты pytest; раздел «Загруженные планы» открывается из меню.

---

## Phase 3: User Story 1 - Посмотреть, что было загружено последними версиями (Priority: P1) 🎯 MVP

**Goal**: выбор N (1–3) → сводка по каждой версии → плоская таблица их строк с понятными
наименованиями.

**Independent Test**: открыть `/plans` при известном состоянии регистра — увидеть сводку и
таблицу строк с корректными данными (`quickstart.md`, сценарий 1).

### Implementation for User Story 1

- [X] T008 [US1] В `web/src/pages/PlansPage.tsx`: селектор количества версий (`SegmentedControl`,
      значения 1/2/3, по умолчанию 1); при монтировании и при смене — вызвать `getLoadBatches(N)`,
      результат закрепить как `batches`/`batchIds` (FR-002, `data-model.md` §2).
- [X] T009 [US1] В `web/src/pages/PlansPage.tsx`: отобразить сводку по каждой версии из `batches`
      (id, дата загрузки, автор, файл, год, вид плана, дата версии плана, число строк) — карточками
      или компактной таблицей (FR-003).
- [X] T010 [US1] В `web/src/pages/PlansPage.tsx`: после резолва `batchIds` вызвать
      `getBatchRows(batchIds, limit, 0)`; отобразить плоскую таблицу — версия, дата загрузки,
      период, вид плана, направление, аналитическая группа (код+наименование), масса; без колонки
      показателя (FR-004, FR-005, `research.md` R3). Зависит от T008.
- [X] T011 [US1] В `web/src/pages/PlansPage.tsx`: если `batches.length === 0` — явное сообщение
      «Загрузок пока нет», а не пустая таблица без объяснения (FR-009, edge case спеки).

**Checkpoint**: US1 работает самостоятельно — просмотр проверяется вручную (`quickstart.md`,
сценарий 1 и 4).

---

## Phase 4: User Story 2 - Скачать загруженные данные файлом (Priority: P2)

**Goal**: кнопка «Скачать» отдаёт ПОЛНЫЙ набор строк закреплённых версий, независимо от текущей
страницы таблицы.

**Independent Test**: выбрать версии так, чтобы таблица была на нескольких страницах; скачать —
убедиться, что в файле ВСЕ строки всех выбранных версий (`quickstart.md`, сценарий 2).

### Implementation for User Story 2

- [X] T012 [US2] В `web/src/pages/PlansPage.tsx`: кнопка «Скачать», вызывающая
      `downloadBatchesExport(batchIds)` — те же закреплённые `id`, что сейчас показаны (FR-007,
      `research.md` R4 — не новый резолв «последних N»).
- [X] T013 [US2] В `web/src/pages/PlansPage.tsx`: индикатор ожидания и блокировка кнопки на время
      формирования файла (FR-010) — оператор не должен путаться, сработала ли кнопка.

**Checkpoint**: US1 и US2 работают вместе — скачанный файл соответствует показанному
(`quickstart.md`, сценарий 2).

---

## Phase 5: User Story 3 - Просмотреть большой объём без потери удобства (Priority: P3)

**Goal**: таблица при 2–3 выбранных версиях (до ~1260 строк) остаётся отзывчивой за счёт
постраничной навигации; сводки версий не зависят от страницы таблицы.

**Independent Test**: выбрать 3 версии — убедиться, что таблица показывает данные порциями с
навигацией, а переключение страницы не перезапрашивает сводки (`quickstart.md`, сценарий 3).

### Implementation for User Story 3

- [X] T014 [US3] В `web/src/pages/PlansPage.tsx`: постраничная навигация таблицы строк (Mantine
      `Pagination`, по образцу `DictsPage.tsx`) — смена страницы вызывает `getBatchRows(batchIds,
      limit, newOffset)` С ТЕМИ ЖЕ `batchIds`, БЕЗ повторного вызова `getLoadBatches` (FR-006, US3
      сценарий 2 спеки). Зависит от T010.
- [X] T015 [US3] В `web/src/pages/PlansPage.tsx`: при смене количества версий (T008) сбрасывать
      смещение таблицы на первую страницу — иначе можно оказаться на несуществующей странице
      нового набора строк (edge case спеки).

**Checkpoint**: все три истории работают вместе — полный сценарий проверен вручную на реальных
данных (`quickstart.md`, сценарий 3).

---

## Final Phase: Polish & Cross-Cutting Concerns

- [X] T016 [P] Backend: `ruff check src tests` и `pytest -q` зелёные на всём наборе (не только
      новый файл из T005).
- [X] T017 Frontend: `cd web && npm run build` (`tsc --noEmit && vite build`) проходит без ошибок.
- [X] T018 Вручную пройти все сценарии `quickstart.md` §5 (US1–US3, пустое состояние, истечение
      сессии) в браузере (`npm run dev`) перед `/speckit-verify`.

---

## Dependencies & Execution Order

### Phase Dependencies

- **Foundational (Phase 2)**: без зависимостей на другие фазы — блокирует ВСЕ истории.
- **US1 (Phase 3)**: зависит от Foundational; MVP-срез.
- **US2 (Phase 4)**: зависит от Foundational и от закреплённых `batchIds` из US1 (T008) — общий
  файл `PlansPage.tsx`, но независимо проверяема своим набором сценариев.
- **US3 (Phase 5)**: зависит от Foundational и от таблицы строк из US1 (T010) — расширяет тот же
  экран, независимо проверяема.
- **Polish (Final Phase)**: после того как все три истории реализованы (входят в объём этого этапа).

### Parallel Opportunities

- T001, T003, T006 — разные файлы, можно параллельно (T002 зависит от T001 логически; T004 — от
  T001–T003; T007 — от T006).
- T016 (backend) не зависит от T017 (frontend) — параллельно.

---

## Implementation Strategy

### MVP First (User Story 1)

1. Phase 2: Foundational.
2. Phase 3: User Story 1 — просмотр сводки и таблицы.
3. **Проверить**: `quickstart.md` сценарий 1 — выбор N показывает корректные сводки и строки.

### Incremental Delivery

1. Foundational → Foundation ready.
2. + US1 → просмотр работает (MVP).
3. + US2 → скачивание отдаёт полный набор, соответствующий показанному.
4. + US3 → большой объём (2–3 версии) остаётся удобным за счёт пагинации.
5. Polish → линтер/тесты/сборка зелёные, ручной прогон пройден → `/speckit-verify`.

# Tasks: Сверка загруженного плана с исходным Excel (F5)

**Input**: Design documents from `specs/004-sverka-s-istochnikom/`

**Prerequisites**: plan.md, spec.md, research.md, data-model.md, contracts/reconcile-endpoint-v1.md, quickstart.md

**Tests**: включены — проект требует зелёные `pytest`/`ruff` перед коммитом (`CLAUDE.md`), F3/F4
покрыты тестами полностью, F5 следует тому же стандарту.

**Organization**: задачи сгруппированы по user story из `spec.md` (P1 построчно, P2 контрольные
суммы, P3 число строк) для независимой реализации и тестирования каждой.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: можно выполнять параллельно (разные файлы, нет зависимости на незавершённые задачи)
- **[Story]**: US1 (построчная сверка) / US2 (контрольные суммы) / US3 (число строк)

## Path Conventions

Single project: `src/`, `tests/` в корне репозитория (см. `plan.md` → Project Structure).

---

## Phase 1: Setup

**Purpose**: подтвердить, что фича не требует нового окружения — только продолжение F3/F4.

- [x] T001 Подтвердить отсутствие новых зависимостей: `requirements.txt`/`requirements-dev.txt` не
  меняются (FastAPI/SQLAlchemy/openpyxl уже есть); venv CI (`.venv-ci`) из F4 переиспользуется как
  есть.

**Checkpoint**: окружение готово, отдельной настройки не требуется.

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: точка входа `/reconcile` + общие структуры данных, без которых ни одна из трёх
user story не может быть реализована.

**⚠️ CRITICAL**: ни одна из Phase 3–5 не начинается до завершения этой фазы.

- [x] T002 [P] Добавить в `src/app/planning/models.py` `SourceAggregate` и `AggregateScope`
  (frozen dataclasses, без SQLAlchemy/FastAPI) — поля и семантика по `data-model.md §1–2`.
- [x] T003 [P] Добавить в `src/app/planning/parser.py` функцию
  `extract_source_aggregates(worksheet, *, year, plan_kind) -> list[SourceAggregate]`: второй
  проход по годовой раскладке, переиспользующий `_row_cells`/`_parse_header_row`/логику обхода
  блоков из `_parse_annual`, захватывающий подытоги блока, блок «ИТОГ» и столбец «Год» с их
  `scope` (соответствие — таблица в `research.md §R3`). Для оперативной раскладки — пустой список
  (в контракте `parsing-rules.md` для неё агрегатов нет). Существующие `parse_plan_output`/
  `_parse_annual`/`_parse_operational` НЕ изменяются.
- [x] T004 Создать `src/app/planning/reconciliation.py` с
  `async def fetch_load_batch_or_404(session, load_batch_id) -> LoadBatch` (SQLAlchemy `select` по
  `LoadBatch.id`; ненайденный `id` — доменное исключение `ReconciliationNotFoundError`, отдельное
  от `LoadRejectedError`, т.к. это `404`, не `400`).
- [x] T005 В `reconciliation.py`: `async def fetch_current_registry_rows(session, *, plan_kind_code,
  year) -> list[RegistryRow]` — оборачивает `queries.current_plan_statement()`, фильтрует по
  `plan_kind_code`, `indicator_code == layouts.INDICATOR_CODE`, `period` в границах года
  (`[date(year,1,1), date(year,12,1)]`); `RegistryRow` — простой dataclass-срез нужных колонок
  (`period`, `direction_code`, `analytic_group_code`, `mass_g`) — реального ORM-объекта из-под
  подзапроса `current_plan_statement()` наружу не отдаём.
- [x] T006 В `reconciliation.py`: dataclasses отчёта `RowDiscrepancy`, `AggregateCheck`,
  `RowCountCheck`, `ReconciliationReport` (поля — `data-model.md §5`) и функция
  `def tolerance(n_terms: int) -> Decimal` (`data-model.md §4`: `max(Decimal("0.01"),
  Decimal("0.005") * n_terms)`).
- [x] T007 В `src/app/routers/plan_output.py` добавить `POST /reconcile`: принять `file`
  (`UploadFile`) + `load_batch_id` (`Form(..., int)`), вызвать `fetch_load_batch_or_404`
  (`ReconciliationNotFoundError` → `HTTPException(404)`), распарсить файл параметрами из найденной
  записи (`parse_plan_output(..., plan_kind=batch.param_plan_kind, year=batch.param_year, ...)`;
  `ParsingError`/`LoadRejectedError` → `HTTPException(400)`, как у `/load`, тексту причины
  предшествует «Сверка», не «Загрузка» — см. `contracts/reconcile-endpoint-v1.md`), транслировать
  метки аналитической группы источника через `writer.load_dimension_index`/
  `build_analytic_group_index` (несопоставленная метка → тот же класс `400`, что при загрузке),
  вызвать `fetch_current_registry_rows`, собрать пока пустой каркас `ReconciliationReport`
  (`row_discrepancies=[]`, `aggregate_checks=[]`, `row_count` — заглушка) и вернуть `200`.
- [x] T008 [P] `tests/unit/test_planning_reconciliation.py`: юнит-тесты `tolerance()` — `tolerance(3)
  == Decimal("0.01")`, `tolerance(420) == Decimal("2.10")`, монотонность по `N` (INV-N); тест
  `fetch_current_registry_rows` — фильтрация по году и `plan_kind_code` на засеянной SQLite БД
  (переиспользовать фикстуры `tests/fixtures_planning.py`).
- [x] T009 [P] `tests/test_plan_output_reconcile.py`: `404` на неизвестный `load_batch_id` без
  попытки разбора файла (INV-Q); `400` на структурно битый файл (переиспользовать фикстуры
  парсера F3); `401` без токена (гард роутера, тот же механизм, что у `/load`).

**Checkpoint**: `/reconcile` существует, находит версию по `load_batch_id`, разбирает файл её
параметрами, отклоняет структурные ошибки тем же способом, что `/load`; отчёт пока пустой.

---

## Phase 3: User Story 1 — Построчная сверка листовых фактов (Priority: P1) 🎯 MVP

**Goal**: каждая листовая ячейка источника сравнивается со строкой текущей версии регистра;
искажения и пропуски обнаруживаются с точными координатами.

**Independent Test**: загрузить план, сверить тем же файлом → `row_discrepancies == []`; испортить
одно значение массы в файле сверки (без повторной загрузки) → ровно один `value_mismatch` с
ожидаемыми координатами и дельтой; убрать строку из текущей версии — `missing_in_registry`.

### Implementation for User Story 1

- [x] T010 [US1] В `reconciliation.py`: `def build_registry_index(rows: Sequence[RegistryRow]) ->
  dict[tuple, Decimal]` — индекс `(period, direction_code, analytic_group_code) → mass_g`
  (`indicator_code`/`plan_kind_code` те же для всей сверки — не входят в ключ).
- [x] T011 [US1] В `reconciliation.py`: `def compare_leaf_rows(source_rows: Sequence[PlanOutputRow],
  registry_index: dict) -> list[RowDiscrepancy]` — для каждой строки источника (с уже
  транслированным кодом группы) искать ключ в индексе; точное сравнение `Decimal`; при отсутствии
  ключа — `missing_in_registry`, при несовпадении значения — `value_mismatch` с `delta = actual -
  expected` (`data-model.md §5.2`). Обратное направление (регистр → источник) НЕ проверяется
  (`plan.md`, решение 4).
- [x] T012 [US1] Дополнить `POST /reconcile` (T007): вызвать `build_registry_index` +
  `compare_leaf_rows`, положить результат в `row_discrepancies`; временно
  `status = "match" if not row_discrepancies else "discrepancies_found"` (финализируется в US2/US3).

### Tests for User Story 1

- [x] T013 [P] [US1] `tests/unit/test_planning_reconciliation.py`: `compare_leaf_rows` — полное
  совпадение (пустой список); одна искажённая масса (INV-L, ровно один `value_mismatch`, верная
  дельта); одна отсутствующая в регистре строка (INV-M); строка регистра без пары в источнике —
  НЕ порождает расхождение (граница из `plan.md`).
- [x] T014 [US1] `tests/test_plan_output_reconcile.py`: happy-path — загрузить годовой файл через
  `/load`, сверить тем же файлом → `row_discrepancies == []`, `status` пока не «discrepancies_found»
  по этой причине; сценарий с искажённым значением массы в файле сверки → ровно один
  `value_mismatch` с координатами, совпадающими с местом искажения в файле.

**Checkpoint**: US1 полностью работает и тестируется независимо от US2/US3.

---

## Phase 4: User Story 2 — Контрольные суммы против отброшенных агрегатов (Priority: P2)

**Goal**: агрегаты источника («ИТОГ», подытоги, столбец «Год»), которые не грузятся, сравниваются
с пересчитанными суммами регистра с допуском на округление; расхождения сверх допуска — ошибка,
внутри допуска — фиксируются, но не считаются ошибкой.

**Independent Test**: сверка полностью согласованного годового плана → все `aggregate_checks[].
within_tolerance == true` (реальные данные: грандтотал расходится на ~0.03 г при допуске ≥2.10 г);
искусственно убрать из регистра все строки одного направления → подытоги и грандтотал,
затрагивающие это направление, показывают `within_tolerance == false`.

### Implementation for User Story 2

- [x] T015 [US2] В `reconciliation.py`: `def compute_aggregate_checks(aggregates:
  Sequence[SourceAggregate], source_rows: Sequence[PlanOutputRow], registry_rows:
  Sequence[RegistryRow]) -> list[AggregateCheck]` — для каждого агрегата: `actual` = сумма
  `registry_rows`, удовлетворяющих `scope` (`data-model.md §3`); `n_terms` = число `source_rows`,
  удовлетворяющих тому же `scope` (`research.md R4` — счёт по источнику, не по регистру, INV-O);
  `tolerance = tolerance(n_terms)`; `within_tolerance = abs(actual - expected) <= tolerance`.
- [x] T016 [US2] Дополнить `POST /reconcile`: вызвать `extract_source_aggregates` (T003) на
  распарсенном листе, передать в `compute_aggregate_checks` вместе с `source_rows`/
  `registry_rows`, положить в `aggregate_checks`; уточнить финальный `status` — любой
  `within_tolerance == false` переводит его в `"discrepancies_found"`.

### Tests for User Story 2

- [x] T017 [P] [US2] `tests/unit/test_planning_reconciliation.py`: `compute_aggregate_checks` на
  фикстуре годового плана — грандтотал и все подытоги направлений в допуске при полном совпадении
  источника и регистра; сценарий с урезанным по одному направлению регистром → подытог этого
  направления и грандтотал превышают допуск, подытоги ДРУГИХ направлений — нет; `n_terms`
  считается по источнику независимо от того, что пропало из регистра (INV-O).
- [x] T018 [US2] `tests/test_plan_output_reconcile.py`: сверка реалистичного годового файла — все
  `aggregate_checks[].within_tolerance == true`, `status` не переходит в `"discrepancies_found"` по
  этой причине; сценарий с пропавшим из регистра целым направлением → `within_tolerance == false`
  для затронутых подытогов/грандтотала, `status == "discrepancies_found"`.

**Checkpoint**: US1 + US2 работают вместе; построчные и агрегатные проверки независимы друг от
друга (можно сломать одну, не задев другую).

---

## Phase 5: User Story 3 — Проверка числа строк (Priority: P3)

**Goal**: число листовых фактов источника сравнивается с `load_batch.row_count` проверяемой
версии — быстрый числовой индикатор целостности.

**Independent Test**: сверка файла, совпадающего по объёму с `row_count` — `row_count.match ==
true`; файл с добавленной/удалённой строкой относительно загруженного — `match == false` с обоими
значениями в отчёте.

### Implementation for User Story 3

- [x] T019 [US3] В `reconciliation.py`: `def check_row_count(source_count: int, load_batch:
  LoadBatch) -> RowCountCheck` (`data-model.md §5.1`).
- [x] T020 [US3] Дополнить `POST /reconcile`: вызвать `check_row_count(len(source_rows), batch)`,
  положить в `row_count`; финализировать `status` — `row_count.match == false` также переводит его
  в `"discrepancies_found"` (совместно с условиями US1/US2 — `data-model.md §5`).

### Tests for User Story 3

- [x] T021 [P] [US3] `tests/unit/test_planning_reconciliation.py`: `check_row_count` — совпадение и
  несовпадение (оба поля видны в результате).
- [x] T022 [US3] `tests/test_plan_output_reconcile.py`: файл сверки с одной лишней листовой строкой
  относительно загруженного (без повторной загрузки) → `row_count.match == false`,
  `source_count != load_batch_row_count`, `status == "discrepancies_found"`.

**Checkpoint**: все три проверки собраны в единый отчёт; `status` — финальная агрегация всех трёх.

---

## Phase 6: Polish & Cross-Cutting Concerns

**Purpose**: инварианты, затрагивающие всю фичу, и синхронизация документации.

- [x] T023 [P] `tests/test_plan_output_reconcile.py`: INV-J — снимок состояния БД (счётчики строк
  `plan_output_fact`/`load_batch`/справочников) до и после вызова `/reconcile` идентичен для ВСЕХ
  сценариев (совпадение, расхождения, отказы `400`/`404`).
- [x] T024 [P] `tests/test_plan_output_reconcile.py`: несопоставленная метка аналитической группы
  в файле, поданном на сверку → `400`, сообщение содержит «Сверка» (не «Загрузка»), тем же классом
  reject-don't-map, что при загрузке (INV-P).
- [x] T025 Обновить `docs/roadmap.md`: статус F5 → реализован; закрыть находку «нужен допуск
  сверки» ссылкой на реализованную формулу `max(0.01, 0.005×N)`.
- [x] T026 Прогнать `quickstart.md` целиком в venv CI (`ruff check src tests`, `pytest -q`) — все
  тесты зелёные, ruff чист; при доступности docker — также
  `docker compose -f docker-compose.dev.yml exec app pytest -q`.

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (Phase 1)**: без зависимостей.
- **Foundational (Phase 2)**: зависит от Setup; БЛОКИРУЕТ все user story.
- **User Stories (Phase 3–5)**: каждая зависит только от Foundational — реализуются в любом порядке
  или параллельно; рекомендованный порядок — по приоритету P1 → P2 → P3 (так и MVP раньше).
- **Polish (Phase 6)**: зависит от завершения всех трёх user story.

### User Story Dependencies

- **US1 (P1)**: только Foundational. Не зависит от US2/US3.
- **US2 (P2)**: только Foundational. Использует `SourceAggregate`/`extract_source_aggregates`
  (T002/T003, Foundational) — не пересекается по файлам с US1 (`compare_leaf_rows` vs
  `compute_aggregate_checks`), кроме общей точки сборки ответа в `plan_output.py` (T012 vs T016 —
  последовательны, не параллельны, один файл).
- **US3 (P3)**: только Foundational. Не пересекается по файлам ни с US1, ни с US2, кроме той же
  точки сборки ответа (T020 после T012/T016).

### Within Each User Story

- Реализация → тесты (или тесты первыми, если строго TDD — порядок в списке не предписывает этого
  жёстко, но тесты должны падать до реализации и проходить после).
- Каждая story — самостоятельный, независимо проверяемый инкремент.

### Parallel Opportunities

- T002 и T003 — разные файлы (`models.py`/`parser.py`), параллельно.
- T008 и T009 — разные файлы, параллельно, после T002–T007.
- Внутри каждой story: юнит-тест (`test_planning_reconciliation.py`) и эндпоинт-тест
  (`test_plan_output_reconcile.py`) — параллельно, но оба ПОСЛЕ соответствующей implementation-задачи
  той же story (иначе нечего тестировать).
- Задачи T012/T016/T020 (правки `plan_output.py`) — строго последовательны (один файл, каждая
  дополняет предыдущую), несмотря на принадлежность разным story.

---

## Parallel Example: Foundational

```bash
Task: "Добавить SourceAggregate/AggregateScope в src/app/planning/models.py"
Task: "Добавить extract_source_aggregates() в src/app/planning/parser.py"
```

## Parallel Example: после Foundational — тесты фундамента

```bash
Task: "Юнит-тесты tolerance()/fetch_current_registry_rows в tests/unit/test_planning_reconciliation.py"
Task: "Тесты 404/400/401 эндпоинта в tests/test_plan_output_reconcile.py"
```

---

## Implementation Strategy

### MVP First (User Story 1 Only)

1. Phase 1 (Setup) → Phase 2 (Foundational) → Phase 3 (US1).
2. **Остановиться и проверить**: `/reconcile` обнаруживает построчные расхождения — этого уже
   достаточно, чтобы поймать искажение конкретного значения при загрузке (главная ценность F5 по
   `spec.md`).

### Incremental Delivery

1. Setup + Foundational → фундамент готов (эндпоинт есть, отчёт пуст).
2. + US1 → построчная сверка → MVP.
3. + US2 → контрольные суммы (ловит структурные ошибки, которые построчная сверка может не
   покрыть содержательно — например, целиком пропавший блок направления).
4. + US3 → число строк (самая быстрая, но не самая содержательная проверка — уместна последней).
5. + Polish → инварианты «не пишет в БД» и «reject-don't-map» покрыты сквозными тестами.

## Notes

- Все три user story делят один и тот же ответ эндпоинта (`ReconciliationReport`) и один и тот же
  файл роутера — поэтому «независимость» здесь означает «можно реализовать и проверить логику
  каждой проверки в `reconciliation.py` по отдельности», а не «эндпоинт можно задеплоить после
  каждой story по отдельности» (это один MR, как F3/F4 в этом форке).
- Коммит — после каждой задачи или логической группы, тесты — зелёные перед коммитом (`CLAUDE.md`).
- Golden-master не требуется (нет write-payload, принцип III касается записи, не чтения).

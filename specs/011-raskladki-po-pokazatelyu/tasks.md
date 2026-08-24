# Tasks: F9.2 — Раскладки и шаблоны по показателю

**Input**: Design documents from `/specs/011-raskladki-po-pokazatelyu/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md),
[data-model.md](data-model.md),
[contracts/parsing-rules-multi-indicator.md](contracts/parsing-rules-multi-indicator.md),
[contracts/reconciliation-by-measure.md](contracts/reconciliation-by-measure.md)

**Tests**: обязательны — CLAUDE.md требует зелёные `pytest`/`ruff` перед коммитом; часть правок
(диапазон меры, сверка) затрагивает существующие гарантии и без теста регрессия не будет видна.

## Format: `[ID] [P?] [Story] Description`

- **[P]** — можно делать параллельно (разные файлы, нет зависимости от незавершённых задач)
- **[Story]** — к какой пользовательской истории относится (US1…US4 из spec.md; нумерация задач —
  не нумерация историй spec.md — US1/US2/US3/US4 здесь соответствуют историям 1–4 spec.md один в один)

---

## Phase 1: Setup

**Purpose**: убедиться, что проверки исполнимы до правок (docker недоступен — venv)

- [X] T001 Прогнать базовую линию: `.venv/Scripts/python.exe -m pytest -q` и
      `.venv/Scripts/python.exe -m ruff check src tests` — зафиксировать зелёное состояние до правок

---

## Phase 2: Foundational (блокирующие пререквизиты)

**Purpose**: объявления «раскладка/мера/направления по показателю» и точки расширения payload —
общие для всех историй; без них ни блочная, ни плоская раскладка не реализуемы

**⚠️ CRITICAL**: ни одна пользовательская история не начинается до завершения этой фазы

- [X] T002 Создать `src/app/planning/indicators.py`: `LAYOUT_BY_INDICATOR` (Literal["block","flat"],
      только для «Годовой», research.md R4), `TEMPLATE_DIRECTIONS_EXCLUDED` (исключение «ОСП» из ДВУХ
      новых блочных показателей — «Плана выпуска» правка не касается, см. research.md R8),
      `INDICATOR_TITLE_ALIASES` (`"Остатки"→"План остатков"`, `"ОБ-ть"→"План оборачиваемости"`,
      research.md R1/R3, data-model.md §2)
- [X] T003 [P] В `src/app/planning/measures.py`: `MEASURE_RANGE[MARGIN]` → `(-_MONEY_MAX, _MONEY_MAX)`;
      добавить `BLOCK_LAYOUT_MEASURE: dict[str, str]` (зеркало «показатель → мера блочной ячейки»,
      research.md R2, data-model.md §1)
- [X] T004 [P] В `src/app/planning/models.py`: добавить `BatchMeta.skipped_preamble: tuple[str, ...] =
      ()` (data-model.md §3); докстринг — что поле не входит в состав измерений/ресурсов регистра
- [X] T005 [P] Уточнить докстринг `round_mass`/`is_mass_representable`/`MASS_MAX` в
      `src/app/planning/layouts.py`: эти функции применяются ко всем мерам с 2 знаками, не только к
      массе (research.md R9) — без переименования и без изменения поведения
- [X] T006 Расширить сигнатуру `parse_plan_output` в `src/app/planning/parser.py`: параметр
      `indicator: str = layouts.INDICATOR_CODE`; переписать диспетчеризацию на
      `indicators.LAYOUT_BY_INDICATOR` для «Годовой» (block → `_parse_annual`, flat → `_parse_sales`) и
      явную проверку «Оперативный» допустим только с показателем «План выпуска» — иначе
      `ParsingError` с текстом, называющим оба параметра (FR-001/FR-002/FR-020, data-model.md §4).
      `_parse_sales` на этом шаге ещё не существует (появится в Phase 4/US2) — ссылка по имени
      разрешится к моменту первого реального вызова с `indicator="План продаж"`, не раньше
- [X] T007 Расширить `extract_source_aggregates` в `src/app/planning/parser.py` параметром `indicator`;
      вернуть `[]`, если `indicators.LAYOUT_BY_INDICATOR.get(indicator) == "flat"` (FR-012), иначе
      поведение для «Годовой»/блочных показателей не меняется

**Checkpoint**: модуль `indicators.py` существует и импортируется; `parse_plan_output` принимает
`indicator` и не ломает вызовы по умолчанию (проверяется в Phase 3/T013)

---

## Phase 3: User Story 1 — Оператор загружает годовой план остатков или оборачиваемости (Priority: P1)

**Goal**: блочная раскладка с титульной строкой и месяцами в произвольных столбцах разбирается;
значение уходит в меру, которую несёт показатель.

**Independent Test**: синтетический файл с преамбулой и месяцами в `B..M`, показатель «План остатков»
и отдельно «План оборачиваемости» → payload без структурного отказа, значения в нужной мере,
преамбула видна в `BatchMeta.skipped_preamble`.

### Tests for User Story 1

- [X] T008 [P] [US1] Добавить в `tests/fixtures_planning.py`: `block_fixture_with_preamble_cells()`
      (титульная строка `B1="Остатки"` + блок направления, месяцы в `B..M`), вариант с титулом
      `"ОБ-ть"`, вариант с титулом, СОВПАДАЮЩИМ по `INDICATOR_TITLE_ALIASES` с ДРУГИМ показателем, чем
      параметр вызова
- [X] T009 [US1] Тесты в `tests/unit/test_planning_parser.py`: преамбула не отклоняет файл и попадает в
      `meta.skipped_preamble`; месяцы в `B..M` дают тот же результат, что в `D..O`; значения показателя
      «План остатков» — в `mass_g`, показателя «План оборачиваемости» — в `turnover_months`, остальные
      меры строки пусты; несовпадение титульной метки с параметром `indicator` → `ParsingError`
      (FR-017/Clarifications Q2); нераспознанная строка ПОСЛЕ первой успешной шапки — по-прежнему
      жёсткий отказ (не поглощается как преамбула, research.md R1)
- [X] T010 [P] [US1] Тест регрессии в `tests/unit/test_planning_parser.py`: существующие вызовы
      `parse_plan_output` для «Плана выпуска» без параметра `indicator` (или с дефолтом) дают тот же
      результат, что до этой фичи (SC-005)

### Implementation for User Story 1

- [X] T011 [US1] В `_parse_annual` (`src/app/planning/parser.py`): строка — кандидат в преамбулу, только
      если шапка блока ещё ни разу не распознана в этом файле И столбец A (direction) этой строки
      пуст; такая строка не поднимает `ParsingError`, а добавляется в список `skipped` (текст первой
      непустой ячейки); строка с непустым столбцом A всегда разбирается СТРОГО существующей
      `_parse_header_row` (raise на любой дефект), независимо от того, была ли уже преамбула —
      различие именно по столбцу A, а не по «успеху/неуспеху» разбора, обязательно (research.md R1:
      иначе опечатка в шапке ПЕРВОГО блока молча превращается в преамбулу, а не в отказ); при
      распознанном титуле (`indicators.INDICATOR_TITLE_ALIASES`), отображённом на показатель, ОТЛИЧНЫЙ
      от параметра `indicator`, — немедленный `ParsingError`
- [X] T012 [US1] В `_parse_annual`: принять параметр `indicator`, писать значение ячейки в поле
      `measures.BLOCK_LAYOUT_MEASURE[indicator]` вместо жёстко зашитого `mass_g` (round/validate той же
      функцией `round_mass`/`is_mass_representable`, R9); вернуть `(rows, skipped)` вызывающему коду
      (`parse_plan_output` кладёт `skipped` в `BatchMeta.skipped_preamble`)

**Checkpoint**: US1 самостоятельно работает — блочные раскладки остатков/оборачиваемости грузятся

---

## Phase 4: User Story 2 — Оператор загружает годовой план продаж (плоская раскладка) (Priority: P1)

**Goal**: новая плоская раскладка с датой из данных, тремя мерами и видом договора из файла.

**Independent Test**: синтетический плоский файл (≥ 30 строк, оба вида договора, вариативно пустые
меры, включая отрицательную маржу) → одна строка payload на строку файла, меры/период/вид договора
верны построчно; несовпадение года данных с параметром → отказ.

### Tests for User Story 2

- [X] T013 [P] [US2] Добавить в `tests/fixtures_planning.py`: `sales_fixture_cells()` (шапка «Период |
      Направление | Вид договора | Аналитическая группа | Масса | Выручка | Маржа», ≥ 10 строк, оба
      значения вида договора, вариативно пустые ячейки трёх мер, минимум одна строка с отрицательной
      маржой), `sales_fixture_year_mismatch_cells()` (одна дата другого года), вариант с переставленными
      столбцами шапки (устойчивость к порядку, как у месяцев)
- [X] T014 [US2] Тесты в `tests/unit/test_planning_parser.py`: одна строка payload на строку файла;
      `period` НЕ нормализуется к 1-му числу (Clarifications Q1); пустая ячейка меры → мера отсутствует
      (не 0); отрицательная маржа принимается структурно; `contract_type_code` — из столбца как есть (не
      `None`); несовпадение года → детерминированный отказ с координатой; переставленные столбцы шапки
      дают тот же результат
- [X] T015 [P] [US2] Тест в `tests/unit/test_planning_parser.py`: `extract_source_aggregates` для
      показателя «План продаж» возвращает `[]` независимо от содержимого файла (FR-012)

### Implementation for User Story 2

- [X] T016 [US2] Реализовать `_parse_sales(worksheet, *, year, plan_kind, indicator)` в
      `src/app/planning/parser.py`: шапка по подписям столбцов (не по буквам), обязательные подписи
      «Период»/«Направление»/«Аналитическая группа» — отсутствие любой до чтения строк данных →
      структурный отказ; для каждой строки — дата ячейки «Период» как `period` (без нормализации),
      сверка `period.year == year` (иначе немедленный отказ с координатой строки), `direction_code`/
      `contract_type_code`/`analytic_group_code` — метки как есть, `mass_g`/`revenue`/`margin` — из
      столбцов, пустая ячейка → `None`, непустая → `round_mass`/`is_mass_representable` (R9)
- [X] T017 [US2] Добавить `WritePayload.negative_margin_rows: int = 0` в
      `src/app/planning/writer.py`; посчитать в `build_write_payload` в существующем проходе по
      `measures.measure_values(row)` (без дополнительного прохода по строкам); `write_plan_version`
      логирует значение, если `> 0`, тем же способом, что и `defaults_applied` (FR-021, research.md R6)
- [X] T018 [P] [US2] Тест в `tests/unit/test_planning_writer.py`: строки с отрицательной маржой
      проходят проверку диапазона (расширенный `MEASURE_RANGE[MARGIN]`, T003) и учитываются в
      `negative_margin_rows`; строки с отрицательными массой/выручкой/оборачиваемостью по-прежнему
      отклоняются (диапазон остальных трёх мер не менялся)

**Checkpoint**: US1 и US2 вместе — обе годовые раскладки новых показателей грузятся независимо

---

## Phase 5: User Story 4 — Оператор указывает показатель загрузки явным параметром (Priority: P1)

**Goal**: `POST /plan-output/load` принимает `indicator`, использует его как источник истины, логирует
факт пропуска преамбулы.

**Independent Test**: вызов без параметра показателя ведёт себя как раньше; вызов с явным показателем
кладёт значения в нужную меру; файл с титулом, расходящимся с параметром, отклоняется.

### Tests for User Story 4

- [X] T019 [P] [US4] Тесты в `tests/test_plan_output_load.py`: `POST /load` без параметра `indicator`
      (или с дефолтом «План выпуска») даёт тот же результат, что до фичи (SC-005); с явным `indicator=
      «План остатков»` — записанные строки несут массу, не остальные меры; с файлом остатков и
      параметром `indicator=«План оборачиваемости»` (титул не совпадает с параметром) — `400` с
      сообщением о расхождении

### Implementation for User Story 4

- [X] T020 [US4] В `src/app/routers/plan_output.py`: `IndicatorParam = Literal["План выпуска", "План
      остатков", "План оборачиваемости", "План продаж"]`; добавить `indicator: IndicatorParam =
      Form(default="План выпуска", ...)` в `load_plan_output`, передать в `parse_plan_output(...,
      indicator=indicator)`
- [X] T021 [US4] В `load_plan_output`: если `meta.skipped_preamble` непусто — `log.info("Пропущены
      строки преамбулы перед первой шапкой блока: %s", meta.skipped_preamble)` (research.md R6); JSON
      тело ответа не меняется составом полей

**Checkpoint**: US1/US2/US4 вместе — MVP этапа: три новых показателя грузятся через HTTP с явным
показателем, старое поведение не сломано

---

## Phase 6: User Story 3 — Оператор получает пустой шаблон под нужный показатель (Priority: P2)

**Goal**: `GET /plan-output/template` строит раскладку и колонки по показателю; round-trip
шаблон→заполнение→разбор проходит для всех четырёх показателей.

**Independent Test**: для каждого из четырёх показателей — запрос шаблона → заполнение синтетическими
значениями → разбор тем же показателем → ожидаемые измерения/меры, без структурного отказа.

### Tests for User Story 3

- [X] T022 [P] [US3] Создать `tests/unit/test_planning_template.py` (или расширить существующий тест
      шаблона, если он есть): для «Плана остатков»/«Плана оборачиваемости» — блочный шаблон БЕЗ
      направления «ОСП», без колонок выручки/маржи/вида договора; для «Плана продаж» — плоский шаблон с
      колонками «Период»/«Направление»/«Вид договора»/«Аналитическая группа»/«Масса»/«Выручка»/«Маржа»
- [X] T023 [US3] Round-trip тест в `tests/unit/test_planning_template.py`: для КАЖДОГО из четырёх
      показателей — шаблон, заполненный синтетическими значениями (в т.ч. для продаж — валидная дата,
      известный вид договора), проходит `parse_plan_output` тем же показателем без структурного отказа
      и даёт ожидаемое число строк с ожидаемыми мерами (FR-016, SC-004)

### Implementation for User Story 3

- [X] T024 [US3] Расширить `build_plan_template` в `src/app/planning/template.py`: параметр
      `indicator`; для `indicators.LAYOUT_BY_INDICATOR[indicator] == "block"` — `_build_annual`, но
      `directions` предварительно отфильтрован от `indicators.TEMPLATE_DIRECTIONS_EXCLUDED.get(
      indicator, frozenset())` ДО вызова `_build_annual` (data-model.md §7); для «План продаж» — новая
      `_build_sales(analytic_groups, directions)` (плоский лист с нужной шапкой, опционально —
      строка-подсказка без заполненных мер)
- [X] T025 [US3] В `src/app/routers/plan_output.py`: `indicator: IndicatorParam = Query(default="План
      выпуска", ...)` в `get_plan_output_template` — дефолт нужен для обратной совместимости с уже
      развёрнутым `/template` (см. FR-015/data-model.md §8, правка планового решения «без дефолта» по
      факту падения `tests/test_plan_output_template.py`), передать в `build_plan_template(...,
      indicator=indicator)`; `_INDICATOR_FILENAME_SLUGS` — слаг показателя в имени файла шаблона

**Checkpoint**: все четыре пользовательские истории работают независимо и совместно

---

## Phase 7: Сверка по мере (закрывает FR-012/FR-013, вне отдельной user story)

**Purpose**: `POST /reconcile` не ломается на новых показателях и выполняет проверки, заявленные
контрактом (`contracts/reconciliation-by-measure.md`) — построчно по мерам, контрольные суммы по мере
показателя, отсутствие агрегатов для «Плана продаж» как ожидаемое поведение.

- [X] T026 Обобщить `RegistryRow` в `src/app/planning/reconciliation.py`: все четыре меры
      (`mass_g`/`revenue`/`margin`/`turnover_months`, все `Decimal | None`) вместо только `mass_g`;
      `fetch_current_registry_rows` читает все четыре меры и принимает `indicator_code` параметром
      (data-model.md §6)
- [X] T027 Обобщить `build_registry_index`/`compare_leaf_rows`: сравнение идёт по мерам, присутствующим
      в строке источника (`measures.measure_values(row)`), а не жёстко по `mass_g`
- [X] T028 Обобщить `compute_aggregate_checks`: для блочных показателей суммировать
      `getattr(row, measures.BLOCK_LAYOUT_MEASURE[indicator])`; допуск —
      `tolerance(n_terms, measure_code=measures.BLOCK_LAYOUT_MEASURE[indicator])`
- [X] T029 В `run_reconciliation`: после `fetch_load_batch_or_404` — запрос `DISTINCT indicator_code`
      строк `plan_output_fact` этой версии; ровно одно значение → используется как `indicator` для
      `parse_plan_output`/`extract_source_aggregates`/`fetch_current_registry_rows`; ноль или больше
      одного значения → `ReconciliationRejectedError` (research.md R7)
- [X] T030 [P] Тесты в `tests/unit/test_planning_reconciliation.py`: сверка версии «Плана
      оборачиваемости» — контрольная сумма «Год» сверяется как СУММА месяцев с допуском
      `MEASURE_TOLERANCE["turnover_months"]`; сверка версии «Плана продаж» — `aggregate_checks == []`
      независимо от содержимого файла, построчная проверка и число строк работают; версия с
      несогласованным набором показателей строк → `ReconciliationRejectedError`
- [X] T031 [P] Тест регрессии в `tests/unit/test_planning_reconciliation.py`/
      `tests/test_plan_output_reconcile.py`: сверка существующих версий «Плана выпуска» не меняет
      ожидания (SC-005)

**Checkpoint**: сверка обобщена на меру/показатель, регрессия по плану выпуска отсутствует

---

## Phase 8: Polish — smoke на реальных файлах и финал

- [X] T032 Smoke на реальных файлах ВЫПОЛНЕН планирующим контуром 2026-08-24 (первая попытка
      фиче-чата не нашла файлы: диск `U:` монтируется с задержкой, поиск прошёл до монтирования —
      файлы на месте). Результат — таблица в `quickstart.md`: ост 420 строк (преамбула «Остатки»),
      об-ть 420 (преамбула «ОБ-ть»), продажи 600 (давалец 240 / покупатель 360). Подписи групп,
      направления и виды договора сверены со справочниками боевой БД. Оговорка зафиксирована:
      отрицательной маржи и дат с днём != 1 в образце нет — эти пути остаются на синтетике
- [X] T033 [P] Обновить `specs/001-registr-plan-vypuska/contracts/parsing-rules.md`: внести правила из
      `contracts/parsing-rules-multi-indicator.md` этой фичи в канонический документ (по аналогии с тем,
      как F9.1 внесла дельту контракта регистра в `register-contract.md`)
- [X] T034 [P] Обновить `CLAUDE.md` (карта кода): `src/app/planning/indicators.py` в таблице «Как
      устроен код»
- [X] T035 Финальный прогон: `pytest -q` + `ruff check src tests` целиком, зелёные
- [X] T036 `/speckit-verify` (Opus) — трасса FR-001…FR-022 → код → проверка. Три прогона:
      round 1 — эскалация владельцу (INV-5 ослаблено для многомерных показателей, FR-022/Q6);
      round 2 — та же строгая логика оставалась в `reconciliation.py` (не поправлена при первом
      фиксе) + тихий откат `/template` для (Оперативный, новый показатель); round 3 — окно дат
      сверки (`<= date(year,12,1)`) молча теряло строки продаж после 1 декабря. Все три —
      исправлены и закреплены тестами/фикстурами (в т.ч. `2026-12-15` в `sales_fixture_cells`)
- [X] T037 `/speckit-review` (Opus) — один must-fix (M1: шапка/строка плоской раскладки без
      единого столбца/значения меры проходила разбор и молча не сравнивалась сверкой — тот же
      класс, что находки verify) + 9 should-fix (S2…S10) — все закрыты кодом и тестами (сентинел
      «Итого» в продажах, дубль подписи столбца, диагностика сверки без объявленных мер,
      согласованность `IndicatorParam`/`_INDICATOR_FILENAME_SLUGS`/`BLOCK_LAYOUT_MEASURE`,
      текст отказа после ослабления INV-5, литералы → `layouts.INDICATOR_CODE`, координата дубля
      кортежа с днём и видом договора, версия контракта v1.3.0 + амендмент `reconcile-endpoint-v1.md`).
      M1 дополнительно перепроверен прямым воспроизведением сценария ревьюера
- [ ] T038 Коммит и push в `origin/main` (по явному запросу пользователя; файлы других задач в staging
      area не включать)

---

## Dependencies

```text
Phase 1 (T001)
   ↓
Phase 2 (T002…T007)  ← блокирует всё (indicators.py, измерение диапазона, BatchMeta, диспетчер)
   ↓
Phase 3 US1 (T008…T012)   блочная раскладка — первая, потому что менее рискованная новая функция
Phase 4 US2 (T013…T018)   плоская раскладка продаж — независима от US1 по коду (parser.py разные
                           функции, writer.py трогает только US2) → можно параллельно с Phase 3
   ↓ (обе истории парсинга готовы)
Phase 5 US4 (T019…T021)   HTTP-параметр — зависит от готового parser.py (US1+US2)
Phase 6 US3 (T022…T025)   шаблоны — зависит от indicators.py (Phase 2), независима от US4 по файлам
                           (router.py трогают обе — T020/T021 и T025 последовательно в одном файле)
   ↓
Phase 7 (T026…T031)        сверка — зависит от готовых раскладок (US1/US2) и объявлений (Phase 2)
   ↓
Phase 8 (T032…T038)
```

**Внутри фаз**: задачи с `[P]` — разные файлы либо независимые тесты, идут параллельно. T020/T021/T025
трогают один файл (`app/routers/plan_output.py`) — последовательно. T011/T012 трогают одну функцию
(`_parse_annual`) — последовательно.

## Implementation Strategy

**MVP этапа** = Phase 2 + Phase 3 (US1) + Phase 4 (US2) + Phase 5 (US4): все три новых годовых
показателя грузятся через HTTP с явным параметром `indicator`, обратная совместимость сохранена.

**Полный объём** добавляет US3 (шаблоны — без них показатель грузится, но оператору нечем закрыть
типичный источник расхождения меток) и Phase 7 (сверка — без нее показатель грузится, но
`/reconcile` для него либо падает, либо сравнивает не ту меру).

**Порядок, который нельзя менять**: `indicators.py`/`measures.py`/диспетчер `parse_plan_output`
(Phase 2) — раньше любой раскладки; сверка (Phase 7) — после обеих раскладок парсинга, не раньше (ей
нужны обе функции разбора для регрессионных тестов).

# Tasks: Гигиена схемы регистра захвата — сжатие индексов и проверяемый инвариант гранулярности

**Input**: Design documents from `/specs/015-gigiena-shemy-zahvata/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md), [data-model.md](data-model.md), [quickstart.md](quickstart.md)

**Tests**: включены — REQ-1..REQ-4 мандата явно требуют автоматических проверок (upgrade/downgrade,
негативные тесты на обе неверные комбинации, сверка `rowcount`), это не TDD-стиль по умолчанию, а
прямое требование мандата окна.

**Organization**: US1 (сжатие) полностью независим. US3 (бэкфилл) — БЛОКИРУЮЩЕЕ условие для US2
(структурный инвариант): без заполненного `grain` `NOT NULL`/`CHECK` не сможет включиться на боевых
данных. Это отражено в spec.md явно («без US3 US2 неисполнима на непустой таблице») — единственное
отступление от «истории должны быть независимы» в этой фиче, и оно неизбежно: одна физическая колонка,
один порядок шагов одной ревизии alembic.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: можно делать параллельно (разные файлы, нет зависимости от незавершённой задачи)
- **[Story]**: US1 (сжатие), US2 (структурный инвариант), US3 (бэкфилл — предпосылка US2)
- Пути указаны от корня репозитория

## Phase 1: Setup

- [X] T001 Создать новую ревизию `migrations/versions/0009_capture_hygiene.py` (скелет: `revision =
  "0009_capture_hygiene"`, `down_revision = "0008_mass_fine_measure"`, докстринг по канону `0004`/`0008`
  — что делает миграция, почему боевые данные под ней, ссылка на `research.md`), пустые `upgrade()`/
  `downgrade()`.

---

## Phase 2: Foundational (общее для US2 и US3)

**Purpose**: код, без которого ни бэкфилл, ни структурный инвариант не собираются — общие для обеих
историй, вынесены до них, чтобы не дублировать между фазами.

- [X] T002 [P] В `migrations/versions/0009_capture_hygiene.py` добавить локальные хелперы по канону
  `0004_capture_register.py`: `_is_mssql(bind) -> bool` (обёртка `bind.dialect.name == "mssql"`) и
  константу `CHUNK_ROWS = 5_000` (см. `research.md` §3 — та же величина, что у существующих
  порционных операций регистра захвата, отдельная константа, миграции не импортируют `app.config`).
- [X] T003 [P] В `migrations/versions/0009_capture_hygiene.py` реализовать чистую функцию
  `_reconcile(expected: int, actual: int, *, what: str) -> None`, поднимающую `RuntimeError` с текстом,
  называющим ожидаемое/фактическое число и `what` (например, `"бэкфилл grain у capture_row"`), при
  несовпадении. Без обращения к БД — юнит-тестируется в изоляции (T004).
- [X] T004 [P] Юнит-тест `_reconcile` в `tests/test_migration_0009_capture_hygiene.py`: совпадение чисел
  не бросает, несовпадение бросает `RuntimeError` с обоими числами в сообщении.

**Checkpoint**: скелет ревизии и общий инструментарий готовы — можно параллельно вести US1 и (US3 → US2).

---

## Phase 3: User Story 1 - Регистр укладывается в объявленный бюджет на диске (Priority: P1)

**Goal**: `data_compression = PAGE` на всех индексах `capture_batch` и `capture_row` на MS SQL; шаг не
исполняется на диалектах без понятия сжатия индексов; обратим.

**Independent Test**: применить только эту часть миграции (она не зависит от шагов US2/US3) на
таблице с данными, убедиться, что на SQLite шаг тихо не выполняется, а на компиляции под
`mssql.dialect()` команда содержит `DATA_COMPRESSION = PAGE` и `ONLINE = ON`; `downgrade` возвращает
`NONE` тем же приёмом.

### Implementation for User Story 1

- [X] T005 [US1] В `migrations/versions/0009_capture_hygiene.py::upgrade()` добавить шаг сжатия: на
  MS SQL — `op.execute(text("ALTER INDEX ALL ON capture_batch REBUILD WITH (DATA_COMPRESSION = PAGE,
  ONLINE = ON)"))` и то же для `capture_row`; на прочих диалектах — шаг пропускается (`_is_mssql`,
  T002). Одна строка на таблицу — покрывает кластерный и некластерные индексы разом (см.
  `research.md`, ссылка на заключение владельца, З-9).
- [X] T006 [US1] В `migrations/versions/0009_capture_hygiene.py::downgrade()` добавить симметричный
  откат: `REBUILD WITH (DATA_COMPRESSION = NONE)` на обеих таблицах, тот же диалектный guard.
- [X] T007 [P] [US1] Тест в `tests/test_migration_0009_capture_hygiene.py`: шаг сжатия компилируется в
  SQL, содержащий `DATA_COMPRESSION = PAGE` и `ONLINE = ON` для обеих таблиц (компиляция под
  `mssql.dialect()`, тот же приём, что `_mssql_ddl` в `tests/test_capture_schema.py`).
- [X] T008 [P] [US1] Тест в `tests/test_migration_0009_capture_hygiene.py`: на SQLite `upgrade()` до
  этой ревизии не падает и не пытается выполнить `ALTER INDEX` (миграция реально применяется к
  in-memory БД в рамках прогона — падение здесь означало бы, что диалектный guard не сработал).

**Checkpoint**: сжатие — независимая, полностью протестированная и обратимая часть инкремента.

---

## Phase 4: User Story 3 - Существующие 185 000+ строк получают проверяемую гранулярность без потерь (Priority: P1, предпосылка US2)

**Goal**: у каждой существующей строки `capture_row` появляется `grain`, совпадающий с гранулярностью
её версии; число заполненных строк сверено с числом, посчитанным непосредственно перед шагом;
содержимое прочих колонок не меняется.

**Independent Test**: на SQLite-таблице, наполненной строками нескольких версий обеих гранулярностей
(в том числе версией на несколько тысяч строк — больше `CHUNK_ROWS`, чтобы порционность реально
сработала), выполнить шаги до бэкфилла включительно; сравнить снимок строк (все колонки, кроме
`grain`) до и после — побайтовое совпадение; убедиться, что `grain` каждой строки равен `grain` её
версии.

### Implementation for User Story 3

- [X] T009 [US3] В `src/db/models.py::CaptureRow` добавить колонку `grain: Mapped[str] = mapped_column
  (Unicode(10), nullable=False)` (после `row_no`, перед секцией «поля обеих гранулярностей» — порядок
  колонок модели описывает целевое состояние ПОСЛЕ миграции, как и у прочих полей). Обновить докстринг
  класса: убрать утверждение «`grain` в строке НЕ дублируется» (оно больше не верно) и объяснить
  denormalization-with-FK решение вариантом A (ссылка на `research.md`).
- [X] T010 [US3] В `migrations/versions/0009_capture_hygiene.py::upgrade()` добавить
  `op.add_column("capture_row", sa.Column("grain", sa.Unicode(length=10), nullable=True))` (nullable —
  обязательно на этом шаге, грабля «`ADD COLUMN NOT NULL DEFAULT` заполняет строки МОЛЧА»).
- [X] T011 [US3] В `migrations/versions/0009_capture_hygiene.py` реализовать функцию
  `_backfill_grain(bind, *, chunk_rows: int) -> None`: для каждой версии из `capture_batch` (читая
  `capture_id`, `grain`) считает `SELECT COUNT(*) FROM capture_row WHERE capture_id = :id AND grain IS
  NULL` **до** цикла, затем порционно (диапазон `row_no` внутри `capture_id` — локальный ключ порции,
  см. `research.md` §3, приём `delete_rows_in_chunks` из `src/app/capture/purge.py`) выполняет `UPDATE
  capture_row SET grain = :grain WHERE capture_id = :id AND row_no <= :upper AND grain IS NULL`,
  суммирует `rowcount`, сверяет через `_reconcile` (T003) с числом, посчитанным для этой версии.
  Общий счётчик по всем версиям тоже сверяется с `SELECT COUNT(*) FROM capture_row WHERE grain IS
  NULL`, посчитанным один раз в начале функции.
- [X] T012 [US3] Вызвать `_backfill_grain(op.get_bind(), chunk_rows=CHUNK_ROWS)` из `upgrade()` сразу
  после `T010`.
- [X] T013 [P] [US3] Тест в `tests/test_migration_0009_capture_hygiene.py`: на таблице с версией на
  6 000+ строк (заведомо больше `CHUNK_ROWS`) и версией на несколько десятков строк другой
  гранулярности — после `upgrade()` у каждой строки `grain` равен `grain` её версии, ни одна строка не
  осталась `NULL`, число строк до и после равно.
- [X] T014 [P] [US3] Тест в `tests/test_migration_0009_capture_hygiene.py`: снимок всех прочих колонок
  (кроме `grain`) до и после `upgrade()` побайтово совпадает — бэкфилл не тронул ничего, кроме нового
  признака.
- [X] T015 [P] [US3] Тест в `tests/test_migration_0009_capture_hygiene.py`: версия без строк (0
  строк в `capture_row`) не даёт бэкфиллу упасть и не влияет на сверку (пустой диапазон — не ошибка,
  см. Edge Cases в `spec.md`).

**Checkpoint**: `grain` заполнен и сверен у всех существующих строк — US2 может закрывать инвариант
поверх готовых данных.

---

## Phase 5: User Story 2 - Строка захвата не может нести чужую гранулярность (Priority: P1, зависит от US3)

**Goal**: `grain` NOT NULL, уникальность `(capture_id, grain)` на версии, составной FK, `CHECK`,
защищающий соответствие `grain` и состояния ссылочных колонок — обе неверные комбинации отклоняются
базой данных; путь записи заполняет `grain` у новых строк.

**Independent Test**: попытка вставить `summary`-строку с заполненной ссылкой — отклонена; попытка
вставить `detail`-строку с пустой ссылкой — отклонена; штатная вставка обеих гранулярностей (как её
делает `publish_capture`) — проходит без единого отказа.

### Implementation for User Story 2

- [X] T016 [US2] В `migrations/versions/0009_capture_hygiene.py::upgrade()`, после бэкфилла (T012):
  сделать `capture_row.grain` `NOT NULL` — на MS SQL прямой `op.alter_column("capture_row", "grain",
  existing_type=sa.Unicode(length=10), nullable=False)`; на прочих диалектах —
  `op.batch_alter_table("capture_row")` с тем же `alter_column` (грабля «`ALTER COLUMN` на SQLite не
  существует напрямую»).
- [X] T017 [US2] В том же `upgrade()` добавить `UNIQUE(capture_id, grain)` на `capture_batch`:
  имя `uq_capture_batch_capture_id_grain` (см. `research.md` §8), через `op.batch_alter_table
  ("capture_batch")` на диалектах, требующих пересборки, прямой `op.create_unique_constraint` на MS SQL.
- [X] T018 [US2] В том же `upgrade()` заменить одноколоночный FK на составной: снять
  `fk_capture_row_batch`, создать `fk_capture_row_batch_grain` — `capture_row(capture_id, grain) →
  capture_batch(capture_id, grain)` (оба через `op.batch_alter_table("capture_row")` на диалектах без
  прямого `DROP/ADD CONSTRAINT`, прямые `op.drop_constraint`/`op.create_foreign_key` на MS SQL).
- [X] T019 [US2] В том же `upgrade()` добавить `CHECK`-ограничение `ck_capture_row_grain_matches_
  references` (текст условия — `research.md` §5, `data-model.md`): на MS SQL — явный `op.execute(text(
  "ALTER TABLE capture_row WITH CHECK ADD CONSTRAINT ck_capture_row_grain_matches_references CHECK
  (...)"))`; на прочих диалектах — `batch.create_check_constraint(...)` внутри того же
  `batch_alter_table`, что T016 (пересборка таблицы валидирует условие на всех строках сама).
- [X] T020 [US2] В `migrations/versions/0009_capture_hygiene.py::downgrade()` добавить обратные шаги
  СТРОГО в обратном порядке относительно T016–T019: снять `CHECK` → снять составной FK и вернуть
  одноколоночный `fk_capture_row_batch` → снять `UNIQUE` → сделать `grain` nullable → `DROP COLUMN
  grain` (данные колонки при откате не сохраняются осознанно — она производная, восстановима повторным
  бэкфиллом при повторном `upgrade`).
- [X] T021 [P] [US2] Обновить `src/db/models.py::CaptureBatch.__table_args__`: добавить
  `UniqueConstraint("capture_id", "grain", name="uq_capture_batch_capture_id_grain")` рядом с
  существующим `uq_capture_batch_as_of_grain`.
- [X] T022 [US2] Обновить `src/db/models.py::CaptureRow`: заменить `ForeignKey("capture_batch.
  capture_id", name="fk_capture_row_batch")` у `capture_id` на составной внешний ключ через
  `ForeignKeyConstraint(["capture_id", "grain"], ["capture_batch.capture_id", "capture_batch.grain"],
  name="fk_capture_row_batch_grain")` в `__table_args__`, и добавить в `__table_args__` `CheckConstraint`
  с тем же условием, что T019, имя `ck_capture_row_grain_matches_references`.
- [X] T023 [US2] Обновить `src/app/capture/writer.py::publish_capture`: строка вставки чанка (`insert
  (CaptureRow), [{**row, "capture_id": capture_id} for row in chunk]`) дополняется `"grain": meta.grain`
  у каждой строки — иначе первая публикация после релиза нарушит `NOT NULL` (см. `research.md` §7,
  `data-model.md`).
- [X] T024 [US2] Обновить `src/app/capture/writer.py::build_capture_payload`: каждая строка нагрузки
  дополняется `"grain": meta.grain` симметрично T023 — golden-master обязан отражать реальный INSERT
  (в отличие от `capture_id`, `grain` не зависит от автоинкремента, поэтому включение в эталон законно,
  см. `research.md` §7).
- [X] T025 [US2] Обновить эталонные файлы `tests/golden/capture_write_payload_summary.json`,
  `capture_write_payload_detail.json`, `capture_write_payload_unknown.json`: добавить `"grain":
  "summary"`/`"detail"` в каждый объект `rows[i]` (значение соответствует гранулярности, с которой
  строился эталон в `tests/unit/test_capture_payload.py::_build`). Осознанная правка эталона — не
  автоматическая регенерация (докстринг файла требует явного решения).
- [X] T026 [P] [US2] Негативный тест в `tests/test_capture_schema.py`: вставка строки `capture_row` с
  `grain = "summary"` и заполненной хотя бы одной ссылочной колонкой (`request_ref`) отклоняется
  `IntegrityError` (SQLite реально проверяет `CHECK`, если он объявлен в модели — see T022).
- [X] T027 [P] [US2] Негативный тест в `tests/test_capture_schema.py`: вставка строки `capture_row` с
  `grain = "detail"` и `NULL` в одной из ссылочных колонок отклоняется `IntegrityError`.
- [X] T028 [P] [US2] Тест в `tests/test_capture_schema.py`: штатная вставка `summary`- и `detail`-строк
  (через фикстуры `tests/fixtures_capture.py`) с корректным `grain` проходит без отказа —
  ограничение не сужает существующий контракт приёма (регрессия относительно F8.1).
- [X] T029 [P] [US2] Тест в `tests/test_capture_schema.py`: `capture_row.grain` не может расходиться с
  `capture_batch.grain` через прямую попытку вставить строку с `grain`, отсутствующим в
  `capture_batch` для данного `capture_id` (составной FK отклоняет — `IntegrityError`).
- [X] T030 [US2] Прогнать `pytest tests/unit/test_capture_payload.py tests/test_capture_load.py
  tests/test_capture_load_volume.py` — убедиться, что T023–T025 не сломали существующий приёмный путь и
  его golden-master.

**Checkpoint**: инвариант гранулярности — структурный на всех уровнях (модель, миграция, живой приём).

---

## Phase 6: Полная сборка миграции — сквозная проверка (после US1+US3+US2)

**Purpose**: проверки, которым нужна ЗАВЕРШЁННАЯ ревизия целиком (все шаги вместе), а не одна история.

- [X] T031 upgrade→downgrade→upgrade в `tests/test_migration_0009_capture_hygiene.py` по канону
  `test_migration_0004_capture.py`: накат до `0009_capture_hygiene` на непустой (наполненной фикстурой)
  таблице, откат на `-1`, повторный накат — со сверкой набора таблиц/колонок/ограничений инспектором
  на каждом шаге; число строк `capture_row` до/после цикла совпадает.
- [X] T032 [P] Тест `test_migration_and_models_describe_the_same_capture_schema`-стиля (по канону
  `tests/test_migration_0004_capture.py`) — обновить или дополнить, чтобы снимок схемы миграции
  `0009` и `src/db/models.py::Base.metadata` (`create_all` до `head`) совпадали по `capture_batch`/
  `capture_row`: колонки, PK, `UNIQUE`, индексы, `FOREIGN KEY`. `CHECK`-ограничения SQLAlchemy-inspector
  на SQLite не всегда перечисляет одинаково — при расхождении сузить сравнение с явным объяснением
  (канон `*_AFTER_0003`/`added_after_0004` в существующих тестах миграций).
- [X] T033 ~~Обновить докстринг `tests/test_migration_0004_capture.py`~~ — **при реализации выяснилось,
  что задача избыточна**: единственное место в этом файле, исключающее «добавленные позже» колонки
  (`added_after_0004 = {"rows_purged_at"}`), сравнивает состав колонок **`load_batch`**, а не
  `capture_row`, и только на ревизии `0004`, а не на `head`. Тест, который реально сравнивает схему
  `capture_row`/`capture_batch` с моделями (`test_migration_and_models_describe_the_same_capture_schema`),
  идёт до `head` и сравнивает ФИНАЛЬНОЕ состояние с обеих сторон — специального исключения `grain` ему
  не требуется, он и так видит её с обеих сторон одинаково. Найдено при проверке файла перед правкой,
  не потребовало изменений.
- [X] T034 [P] `ruff check src tests migrations` — 0 замечаний.
- [X] T035 Полный прогон `pytest -q` — **678 passed, 11 deselected** (было 661 база + 17 новых:
  4 в `tests/test_capture_schema.py` + 13 в `tests/test_migration_0009_capture_hygiene.py`, из них
  1 — регрессионный тест на порядок сжатия/UNIQUE, добавлен при фиксе must-fix `/speckit-review`
  круга 1; `deselected` — 11 тестов с маркером `slow`, тем же именованным условием, что и до этой
  фичи, — не гоняются в обычном прогоне, отдельная команда `pytest -m slow`). Число переносится в заморозку
  `docs/handoff/015-freeze.md` и оба вердикта гейтов.

**Checkpoint**: инкремент цел, обратим, не потерял ни строки, не сузил существующий контракт приёма.

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (T001)**: без зависимостей.
- **Foundational (T002–T004)**: зависит от T001 (файл ревизии должен существовать), блокирует US1/US2/US3.
- **US1 (T005–T008)**: зависит только от Foundational — независим от US2/US3 полностью.
- **US3 (T009–T015)**: зависит от Foundational. Модельная правка T009 не блокирует миграционные T010–T012
  (разные файлы), но должна быть сделана в том же PR до `T031`/`T032` (сверка схемы миграция↔модели).
- **US2 (T016–T030)**: зависит от завершения US3 (T010–T012) — `NOT NULL`/`CHECK` требуют заполненного
  `grain`. Внутри US2: T016→T017→T018→T019 (порядок как в `research.md` §2) → T020 (обратный порядок) →
  T021/T022 (модель, параллельно миграции) → T023→T024→T025 (писатель, последовательно — одна цепь
  правок) → T026–T030 (тесты, параллельно между собой после T022/T025).
- **Phase 6 (T031–T035)**: зависит от завершения US1 **и** US3 **и** US2 — проверяет собранную ревизию
  целиком.

### Parallel Opportunities

- T002, T003 — разные функции одного файла, но независимые друг от друга по содержанию; можно писать
  параллельно, коммитить вместе.
- T007, T008 — разные тестовые функции, без зависимости друг от друга.
- T013, T014, T015 — разные тестовые функции над результатом одного и того же `_backfill_grain`.
- T021 (модель `CaptureBatch`) параллельно с T016–T019 (миграция) — разные файлы; синхронизируются
  только в T032.
- T026, T027, T028, T029 — разные тестовые функции, без общего состояния.
- T032, T033, T034 — разные файлы, независимы.

---

## Implementation Strategy

### Рекомендуемый порядок (не MVP-инкременты — одна ревизия, один PR)

В отличие от типичной фичи с независимо разворачиваемыми историями, здесь МЕНЯЕТСЯ ОДНА физическая
ревизия схемы, и не существует промежуточного состояния «выпустили только US1», кроме как отдельным
меньшим PR. Мандат окна допускает такое разделение (см. `docs/task-specs/015-f8-3-capture-hygiene.
task-spec.md`, «одна миграция», «в работу берётся только это») лишь как ОДИН инкремент. Рекомендуемый
порядок работы внутри окна:

1. T001–T004 (Setup + Foundational).
2. T005–T008 (US1) — самая простая и полностью изолированная часть, быстрая победа и проверка
   диалектного ветвления до того, как код усложнится структурным инвариантом.
3. T009–T015 (US3) — бэкфилл на непустых тестовых данных, до того как включать ограничения, которые
   на незаполненных данных немедленно упадут.
4. T016–T030 (US2) — включение ограничений поверх готового бэкфилла плюс правка писателя.
5. T031–T035 (сквозная проверка) — обязательный завершающий шаг перед `/speckit-verify`.

**Остановка перед `/speckit-implement`**: по брифу окна — после `tasks.md` (этот файл) сессия
останавливается и ждёт подтверждения переключения на Sonnet 5 / Medium, прежде чем выполнять T001–T035.

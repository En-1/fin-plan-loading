# Tasks: Мера «масса в чистоте» в регистре захвата

**Input**: Design documents from `/specs/016-capture-mass-fine/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md),
[data-model.md](data-model.md), [quickstart.md](quickstart.md). Контракты (`capture-csv-format.md`,
`capture-load-endpoint.md`, `capture-read-endpoints.md`, `capture-purge-endpoints.md`) уже обновлены
на Phase 1 планирования — правки кода лишь реализуют то, что там записано.

**Tests**: включены — принцип III требует golden-master на `[Δ]`-путь записи (приём и исполнение
удаления), а мандат окна прямо требует тестов на обратную совместимость, `fingerprint`/чексуммы,
перенос в аудит и различение значения/`NULL` на чтении. Это не TDD по умолчанию, а прямое требование
readiness-критериев мандата.

**Organization**: US1 (приём) и US2 (исполнение удаления) оба P1 в spec.md — независимы друг от
друга (разные функции, разные файлы), но оба зависят от Foundational (схема). US3 (чтение) — P2,
зависит только от Foundational (не от US1/US2 содержательно, хотя без принятой версии с мерой
проверить чтение нечем — тестовые данные заводятся напрямую в БД, как и в существующих тестах
удаления).

## Format: `[ID] [P?] [Story] Description`

- **[P]**: можно делать параллельно (разные файлы или непересекающиеся правки одного файла)
- **[Story]**: US1 (приём+чексуммы), US2 (исполнение удаления → аудит), US3 (чтение)
- Пути — от корня репозитория

---

## Phase 1: Setup

- [X] T001 Создать новую ревизию `migrations/versions/0010_capture_mass_fine.py` (скелет: `revision =
  "0010_capture_mass_fine"`, `down_revision = "0009_capture_hygiene"`, докстринг по канону `0008`/
  `0009` — что делает миграция (три `ADD COLUMN NULL`, без бэкфилла), почему `ONLINE = ON` НЕ
  применяется здесь (research.md §7 — решение зафиксировано явно, не по умолчанию), ссылка на
  ADR-0006 и `research.md`), пустые `upgrade()`/`downgrade()`.

---

## Phase 2: Foundational (схема + доменные типы — блокирует все три истории)

**Purpose**: без этих колонок и полей ни приём, ни удаление, ни чтение не работают ни при каком
раскладе.

**⚠️ CRITICAL**: US1/US2/US3 не начинаются до завершения этой фазы.

- [X] T002 В `migrations/versions/0010_capture_mass_fine.py::upgrade()` добавить три
  `op.add_column(..., nullable=True)`: `capture_row.mass_fine_g` (`sa.Numeric(precision=18, scale=3)`),
  `capture_batch.checksum_mass_fine_g` (`sa.Numeric(precision=28, scale=3)`),
  `capture_purge_item.checksum_mass_fine_g` (`sa.Numeric(precision=28, scale=3)`). Без ветвления по
  диалекту (`ADD COLUMN NULL` без `DEFAULT` идентичен на MS SQL и SQLite — канон `0008`/`0007`).
- [X] T003 В `migrations/versions/0010_capture_mass_fine.py::downgrade()` — ПЕРЕД `op.drop_column`,
  по канону `0008_mass_fine_measure.py::downgrade()`: проверить, что ни в одной из трёх колонок нет
  заполненных значений (`SELECT COUNT(*) ... WHERE <колонка> IS NOT NULL` для каждой из трёх таблиц),
  и поднять `RuntimeError` с числом найденных строк при непустом результате — тихая потеря боевых
  данных при откате запрещена принципом III. Затем три `op.drop_column` в порядке, обратном T002.
- [X] T004 [P] В `src/db/models.py::CaptureRow` добавить `mass_fine_g: Mapped[Decimal | None] =
  mapped_column(Numeric(18, 3), nullable=True)` сразу после `mass_g` (симметрично — тот же тип и
  scale). Обновить докстринг класса: указать, что мера может быть `NULL` («неизвестно»/«версия до
  расширения контракта») и это не то же самое, что `0`.
- [X] T005 [P] В `src/db/models.py::CaptureBatch` добавить `checksum_mass_fine_g: Mapped[Decimal |
  None] = mapped_column(Numeric(28, 3), nullable=True)` сразу после `checksum_mass_g`.
- [X] T006 [P] В `src/db/models.py::CapturePurgeItem` добавить `checksum_mass_fine_g: Mapped[Decimal |
  None] = mapped_column(Numeric(28, 3), nullable=True)` сразу после `checksum_mass_g`. Обновить
  докстринг класса (ADR-0006, поправка 1): построчной меры здесь нет и не будет — только сумма.
- [X] T007 [P] В `src/app/capture/models.py`: добавить поле `checksum_mass_fine_g: Decimal | None`
  (после `checksum_mass_g`) в `CaptureMeta`, `CaptureAccepted` и `CaptureVersionSnapshot`.
- [X] T008 Новый тестовый файл `tests/test_migration_0010_capture_mass_fine.py`: `upgrade → downgrade
  → upgrade` по канону `test_migration_0004_capture.py`/`test_migration_0009_capture_hygiene.py` —
  накат на таблицах с фикстурными данными (`tests/fixtures_capture.py::seed_versions`), проверка
  наличия и типа/nullable трёх новых колонок инспектором, откат, повторный накат; число строк
  `capture_row` и версий до/после цикла совпадает.
- [X] T009 [P] В `tests/test_migration_0010_capture_mass_fine.py`: тест guard'а из T003 — заполнить
  `checksum_mass_fine_g` у существующей версии (`seed_versions` + прямой `UPDATE`), вызвать
  `downgrade()`, убедиться, что он падает `RuntimeError`, а не тихо удаляет колонку с данными; на
  пустых (`NULL`) данных тот же `downgrade()` проходит (это и есть штатный путь T008).
- [X] T010 [P] Расширить `tests/test_capture_schema.py`: три новых колонки существуют с ожидаемым
  типом `NUMERIC(p,s)` и `nullable=True` — тем же приёмом компиляции под `mssql.dialect()`
  (`_mssql_ddl`), что и у существующих проверок колонок этого регистра.

**Checkpoint**: схема и доменные типы готовы — US1/US2/US3 можно вести параллельно.

---

## Phase 3: User Story 1 - Регистр принимает и хранит массу в чистоте (Priority: P1) 🎯 MVP

**Goal**: приём сохраняет `mass_fine_g` построчно и считает `checksum_mass_fine_g` по версии;
payload без меры (старый контракт) принимается без изменений; расхождение декларации и факта
(включая рассинхрон «легаси-заголовок + объявленная сумма» и наоборот) отклоняется тем же
`checksum_mismatch`/`checksum_conflict`, что и сегодня.

**Independent Test**: см. spec.md, US1 — четыре acceptance-сценария (полная мера, частичная,
легаси-payload, идемпотентный повтор с расхождением по новой мере).

### Implementation for User Story 1

- [X] T011 [US1] В `src/app/capture/csv_reader.py` добавить константы: `COLUMNS_SUMMARY_EXTENDED =
  COLUMNS_SUMMARY + ("mass_fine_g",)`, `COLUMNS_DETAIL_EXTENDED = COLUMNS_SUMMARY_EXTENDED +
  COLUMNS_DETAIL_EXTRA`, `HEADER_VARIANTS_BY_GRAIN: dict[str, tuple[tuple[str, ...], tuple[str,
  ...]]] = {GRAIN_SUMMARY: (COLUMNS_SUMMARY, COLUMNS_SUMMARY_EXTENDED), GRAIN_DETAIL: (COLUMNS_DETAIL,
  COLUMNS_DETAIL_EXTENDED)}`, `MEASURE_COLUMNS_OPTIONAL: tuple[str, ...] = ("mass_fine_g",)`
  (research.md §1).
- [X] T012 [US1] В `src/app/capture/csv_reader.py::CaptureRowReader.__init__`: убрать
  `self._columns = COLUMNS_BY_GRAIN[grain]` (переносится в `_read_header`, T013); заменить
  `self.checksum_mass_g = _ZERO` блок — добавить `self.checksum_mass_fine_g: Decimal | None = None`
  (плейсхолдер до чтения заголовка — окончательное значение задаёт T013).
- [X] T013 [US1] Переписать `CaptureRowReader._read_header`: сравнить фактический заголовок с ОБОИМИ
  вариантами `HEADER_VARIANTS_BY_GRAIN[self._grain]` (legacy, extended); при совпадении с legacy —
  `self._columns = legacy`; при совпадении с extended — `self._columns = extended` И
  `self.checksum_mass_fine_g = _ZERO` (единственное место, где `None` меняется на аккумулятор —
  research.md §3); при совпадении с обоими не первого — отказ `header_mismatch` с сообщением,
  перечисляющим ОБА ожидаемых варианта и полученный заголовок (контракт `capture-csv-format.md` §3).
- [X] T014 [US1] В `src/app/capture/csv_reader.py` добавить `_parse_optional_measure(value: str,
  row_no: int, column: str) -> Decimal | None`: пустая строка (после уже выполненного `strip()` в
  `_parse_value`) → `None`; иначе — делегировать в `_parse_measure` (те же правила: неотрицательное,
  ≤3 знака дробной части, без экспоненты). В `_parse_value` добавить ветку `if column in
  MEASURE_COLUMNS_OPTIONAL: return _parse_optional_measure(value, row_no, column)` ПЕРЕД проверкой
  `MEASURE_COLUMNS` (непересекающиеся множества, порядок не принципиален, но так нагляднее).
- [X] T015 [US1] В `CaptureRowReader._build_row`: после существующего накопления
  `self.checksum_qty_pcs += row["qty_pcs"]` / `self.checksum_mass_g += row["mass_g"]` добавить: если
  `"mass_fine_g" not in row: row["mass_fine_g"] = None` (легаси-заголовок — колонки не было в
  `self._columns`, цикл по колонкам её не установил); затем `if row["mass_fine_g"] is not None:
  self.checksum_mass_fine_g += row["mass_fine_g"]` (при legacy этот `if` никогда не сработает, потому
  что `row["mass_fine_g"]` всегда `None` — не требует отдельной проверки на `self.checksum_mass_fine_g
  is None`, см. research.md §3).
- [X] T016 [US1] В `src/app/capture/models.py` добавить `_parse_optional_checksum(checksums: dict[str,
  Any], key: str) -> Decimal | None`: `key not in checksums` → `None`; иначе делегировать в
  существующий `_parse_checksum` (переиспользование форматной проверки). В `parse_capture_meta`
  добавить `checksum_mass_fine_g=_parse_optional_checksum(checksums, "mass_fine_g")` в конструктор
  `CaptureMeta`.
- [X] T017 [US1] В `src/app/capture/writer.py::build_batch_values` добавить
  `"checksum_mass_fine_g": meta.checksum_mass_fine_g,` (после `checksum_mass_g`).
- [X] T018 [US1] В `src/app/capture/writer.py::_verify_structure` добавить третью пару в кортеж
  сравнения: `("mass_fine_g", meta.checksum_mass_fine_g, reader.checksum_mass_fine_g)` — БЕЗ новых
  кодов ошибок, тот же `checksum_mismatch` (research.md §4). Это единственная строка, которая
  одновременно проверяет: расхождение суммы ПРИ извлечённой мере И рассинхрон «заголовок ↔
  `meta.checksums.mass_fine_g`» (оба случая дают `None != Decimal` или наоборот).
- [X] T019 [US1] В `src/app/capture/writer.py::_resolve_existing` добавить третью пару в генератор
  `mismatched`: `("mass_fine_g", existing.checksum_mass_fine_g, meta.checksum_mass_fine_g)` —
  закрывает Clarifications из spec.md (симметричная защита идемпотентного повтора).
- [X] T020 [US1] В `src/app/capture/writer.py::publish_capture` и `_resolve_existing`: обе
  конструкции `CaptureAccepted(...)` дополнить `checksum_mass_fine_g=meta.checksum_mass_fine_g,` /
  `checksum_mass_fine_g=existing.checksum_mass_fine_g,` соответственно.
- [X] T021 [US1] В `src/app/routers/capture.py::_accepted_to_jsonable` добавить в `checksums`:
  `"mass_fine_g": None if result.checksum_mass_fine_g is None else str(result.checksum_mass_fine_g),`.
- [X] T022 [P] [US1] Расширить `tests/fixtures_capture.py`: `make_row`/`make_rows` — необязательный
  параметр `mass_fine_g: bool = False`; при `True` добавлять ключ `"mass_fine_g"` в каждую строку,
  ДЕТЕРМИНИРОВАННО пустой у части строк (например, `row_no % 4 == 0`) и заполненный у остальных (тот
  же стиль генерации, что у `mass_g`). `make_meta` — добавить `checksums["mass_fine_g"]` (сумма
  непустых значений), когда строки его несут; `checksums()` — вспомогательная сумма для этого случая
  (не менять сигнатуру существующей функции — добавить отдельную, например
  `mass_fine_checksum(rows) -> Decimal`).
- [X] T023 [P] [US1] Новые golden-файлы `tests/golden/capture_write_payload_summary_mass_fine.json` и
  `tests/golden/capture_write_payload_detail_mass_fine.json` + новые тестовые функции в
  `tests/unit/test_capture_payload.py` (`_build(..., mass_fine=True)` с явным `header=` расширенным
  вариантом через T022) — по канону существующих `test_summary_write_payload_matches_golden`.
  **Найдено при реализации — уточнение этого пункта:** существующие
  `capture_write_payload_{summary,detail,unknown}.json` НЕ остаются побайтово идентичными —
  `build_batch_values` теперь безусловно кладёт `checksum_mass_fine_g` (`null` у легаси-версий), и
  `csv_reader._build_row` всегда устанавливает ключ `mass_fine_g` в каждой строке (тоже `null` у
  легаси). Это ожидаемое расширение формы нагрузки (принцип I, MINOR — новое поле, не смена
  значения существующих), а не рассогласование: три golden-файла регенерированы осознанно — в
  каждый объект добавлено ровно поле со значением `null`, ни одно существующее значение не
  изменилось. Регрессионный тест легаси-пути (FR-007) остаётся в силе: он проверяет ПОВЕДЕНИЕ
  (версия принята, строки не отклонены), а не байтовое совпадение со старой (до этой фичи) формой.
- [X] T024 [P] [US1] Тесты в `tests/test_capture_load.py`: (а) легаси-payload (существующие фикстуры,
  без изменений) принимается как раньше — регрессия; (б) payload с расширенным заголовком, мера
  заполнена на всех строках — версия принята, `checksum_mass_fine_g` равен сумме; (в) расширенный
  заголовок, мера заполнена частично — версия принята, чексумма учитывает только заполненные строки;
  (г) расширенный заголовок БЕЗ `meta.checksums.mass_fine_g` — `422 checksum_mismatch`; (д) легаси
  заголовок С `meta.checksums.mass_fine_g` — `422 checksum_mismatch`.
- [X] T025 [P] [US1] Тест в `tests/test_capture_load.py`: идемпотентный повтор той же пары
  `(as_of, grain)` и того же `fingerprint` — с расхождением ТОЛЬКО по `checksum_mass_fine_g`
  (например, версия принята без меры, повтор её несёт) → `409 checksum_conflict`; повтор с
  СОВПАДАЮЩЕЙ (в т.ч. оба `None`) мерой → `200`, не `201` и не `409` (spec.md, US1, сценарии 4–5).
- [X] T026 [P] [US1] Тест в `tests/test_capture_load.py` или отдельный модуль: значение меры вне
  диапазона (отрицательное, экспоненциальная запись, >3 знаков дробной части) в расширенном заголовке
  отклоняется тем же `row_invalid`, что и у `qty_pcs`/`mass_g` (переиспользование `_parse_measure`
  через `_parse_optional_measure`, T014, — фактически регрессия форматной проверки, а не новая логика).

**Checkpoint**: приём и контрольные суммы полностью реализованы и протестированы независимо от US2/US3.

---

## Phase 4: User Story 2 - Удаление версии не теряет свидетельство о массе в чистоте (Priority: P1)

**Goal**: исполнение удаления переносит `checksum_mass_fine_g` версии в `capture_purge_item` на
момент удаления — включая версии, где мера `NULL`.

**Independent Test**: см. spec.md, US2 — принять версию с заполненной мерой, удалить, прочитать
аудиторскую запись.

### Implementation for User Story 2

- [X] T027 [US2] В `src/app/capture/retention.py`: в ОБОИХ местах, где `select(...)` перечисляет
  колонки `CaptureBatch` для построения `CaptureVersionSnapshot` (план ретенции — функция со
  списком версий, и разрешение одной версии по `capture_id` — см. `data-model.md`), добавить
  `CaptureBatch.checksum_mass_fine_g` в список выбираемых колонок СРАЗУ ПОСЛЕ
  `CaptureBatch.checksum_mass_g`, и `checksum_mass_fine_g=row[N]` в соответствующей конструкции
  `CaptureVersionSnapshot(...)` — индекс `N` пересчитать по факту вставки новой колонки в SELECT
  (существующие индексы после неё сдвигаются на 1).
- [X] T028 [US2] В `src/app/capture/purge.py::_item_values` добавить
  `"checksum_mass_fine_g": version.checksum_mass_fine_g,` (после `checksum_mass_g`) — ADR-0006,
  поправка 2: единственная строка кода, без которой FR-009 не выполняется.
- [X] T029 [US2] В `src/app/routers/capture.py::_item_to_jsonable` добавить в `checksums`:
  `"mass_fine_g": None if version.checksum_mass_fine_g is None else
  str(version.checksum_mass_fine_g),` — тот же приём, что T021 (рассмотреть общий приватный хелпер
  `_optional_decimal_str`, если дублирование покажется избыточным при реализации).
- [X] T030 [P] [US2] Расширить `tests/fixtures_capture.py::seed_versions`: необязательный параметр
  (например, `mass_fine_g_each: Decimal | None = None`) — при задании заполняет `CaptureRow.mass_fine_g`
  и `CaptureBatch.checksum_mass_fine_g` соответствующими значениями у создаваемых версий; по
  умолчанию (`None`) — обе колонки остаются `NULL`, как у существующих боевых версий.
- [X] T031 [P] [US2] Расширить `tests/fixtures_capture.py::registry_snapshot`: добавить
  `"checksum_mass_fine_g"` в кортеж `fields` — снимок «до/после» обязан ловить и эту колонку тоже
  (иначе тест ретенции, сверяющий снимки, не заметил бы регрессию в переносе контрольной суммы).
- [X] T032 [P] [US2] Тест в `tests/test_capture_purge_delete.py` (явное удаление версии,
  `DELETE /capture/batches/{id}`): версия создана с заполненной мерой (T030) → удалена реальным
  прогоном → аудиторская запись `capture_purge_item` несёт ту же `checksum_mass_fine_g`, что была на
  версии непосредственно перед удалением.
- [X] T033 [P] [US2] Тест в `tests/test_capture_purge_delete.py` или `tests/test_capture_retention.py`
  (прогон ретенции): версия БЕЗ меры (по умолчанию, как существующие боевые версии) удаляется штатно
  — аудит несёт `checksum_mass_fine_g = NULL`, удаление не завершается ошибкой (spec.md, US2, edge
  case «версия в процессе удаления» и сценарий 2).
- [X] T034 [P] [US2] Тест в `tests/test_capture_purge_audit.py`: `GET /capture/purge-runs` (или
  соответствующий эндпоинт чтения журнала — уточнить фактическое имя по `routers/capture.py`) отдаёт
  `checksums.mass_fine_g` в позиции журнала — значением у версии с мерой, `null` у версии без.

**Checkpoint**: аудит удаления сохраняет новую меру при любом состоянии версии (с мерой/без,
ретенция/явное удаление).

---

## Phase 5: User Story 3 - Потребитель читает массу в чистоте по строкам слепка (Priority: P2)

**Goal**: `GET /capture/batches/rows` и `GET /capture/batches` отдают `mass_fine_g`, отличая значение
от `NULL` по каждой строке/версии.

**Independent Test**: см. spec.md, US3.

### Implementation for User Story 3

- [X] T035 [US3] В `src/app/capture/queries.py` импортировать `COLUMNS_SUMMARY_EXTENDED` из
  `app.capture.csv_reader`; в `row_to_jsonable` заменить итерацию `for column in COLUMNS_SUMMARY:` на
  `for column in COLUMNS_SUMMARY_EXTENDED:` (research.md §8 — колонка в БД существует у каждой
  строки независимо от того, каким заголовком её приняли; `_scalar` уже обрабатывает `None` → `null`).
- [X] T036 [US3] В `src/app/capture/queries.py::batch_to_jsonable` добавить в `checksums`:
  `"mass_fine_g": _decimal(batch.checksum_mass_fine_g),`.
- [X] T037 [P] [US3] Тест в `tests/test_capture_read.py`: версия с частично заполненной мерой (через
  T022/T030-стиль подготовку данных) — `GET /capture/batches/rows` отдаёт `mass_fine_g` как СТРОКУ
  десятичного значения у заполненных строк и как `null` (не отсутствие ключа) у незаполненных —
  проверка различает оба случая явно (не только «поле есть в структуре ответа», см. F11.1 must-fix,
  на который прямо указывает мандат).
- [X] T038 [P] [US3] Тест в `tests/test_capture_read.py`: версия БЕЗ меры вовсе (легаси, как
  существующие боевые версии) — каждая строка отдаёт `mass_fine_g: null`, а не отсутствие ключа;
  `GET /capture/batches` отдаёт `checksums.mass_fine_g: null` для этой версии.
- [X] T039 [P] [US3] Тест в `tests/test_capture_read.py`: версия с мерой, чексумма которой — `0`
  (расширенный заголовок, но ни одна строка не заполнена — edge case из spec.md) — `checksums.
  mass_fine_g` отдаётся как `"0.000"` (строка), а НЕ `null`: отличие от «меры нет вовсе» проверяется
  явно, иначе легко перепутать в реализации (research.md §3).
- [X] T040 [P] [US3] Убедиться (тестом или явной проверкой в T035), что для `grain = detail` поле
  `mass_fine_g` идёт ДО `request_ref` и остальных `detail`-специфичных полей в структуре ответа —
  порядок ключей не гарантирован контрактом JSON формально, но соответствие `data-model.md`/примеру в
  `capture-read-endpoints.md` стоит держать явным smoke-тестом на состав ключей.

**Checkpoint**: чтение отдаёт новую меру для обеих гранулярностей, различая значение и `NULL`.

---

## Phase 6: Полная сборка — контракт, документация, сквозная проверка

**Purpose**: то, что нельзя привязать к одной истории — обязательный релизный гейт (принцип I) и
финальные числа для заморозки/гейтов.

- [X] T041 ~~Обновить `docs/consumer-guide.md`~~ — **при реализации выяснилось, что задача неверна**:
  `docs/consumer-guide.md` целиком посвящён ПЛАНОВОМУ регистру (`plan_output_fact` и справочники),
  читаемому потребителями напрямую по SQL — сам документ и принцип I (условие «б») называют его
  явно «поскольку путь чтения — прямой SQL». Регистр захвата читается/пишется через HTTP API, а не
  SQL, и его контракт-потребитель — не «читатель по SQL», а ФинПлан (владелец-поставщик данных, см.
  принцип I: «регистр, принадлежащий потребителю... версионирует владелец в своём контракте»).
  Уведомление для API-контракта — это и есть обновление `specs/008-.../contracts/*.md` +
  `specs/009-.../contracts/capture-purge-endpoints.md` с историей версий внутри каждого файла,
  сделанное на Phase 1 планирования (T042 ниже это лишь СВЕРЯЕТ, не создаёт заново). Релизный гейт
  принципа I (условие «б») удовлетворён этими правками контрактов — второй, ошибочной по адресату,
  правки consumer-guide.md для ЭТОГО регистра не требуется. Расхождение с формулировкой Phase 1
  плана зафиксировано здесь, а не исправлено молча.
- [X] T042 Проверить контрактные документы, обновлённые на Phase 1 планирования (`specs/008-.../
  contracts/capture-csv-format.md`, `capture-load-endpoint.md`, `capture-read-endpoints.md`,
  `specs/009-.../contracts/capture-purge-endpoints.md`) — сверить примеры ответов с фактическими
  golden-файлами/тестовыми фикстурами после реализации T011–T040; поправить расхождения, если
  реализация от плана отклонилась осознанно (допустимое отклонение — записать, не молчать).
- [X] T042.5 **Найдено при полном прогоне (не было в исходном составе, прямое следствие T002):**
  `tests/test_migration_0005_purge.py::test_migration_and_models_describe_the_same_journal`
  сравнивает схему `capture_purge_item` НА МОМЕНТ ревизии `0005` с ТЕКУЩИМИ моделями целиком —
  ровно грабля из CLAUDE.md «тест, сравнивающий схему миграции с моделями ЦЕЛИКОМ, краснеет от
  каждой следующей миграции». Новая колонка `checksum_mass_fine_g` (T002) на этой таблице —
  первое расширение `capture_purge_item` после `0005`, и тест ожидаемо покраснел. Пофиксено тем
  же приёмом, что `added_after_0004` в `tests/test_migration_0004_capture.py`: колонка исключена
  из сравнения по имени, с той же оговоркой в комментарии (тест проверяет состояние НА
  РЕВИЗИЮ, а не «когда-либо»). Не расширение мандата — прямое следствие добавления колонки,
  без которого зелёный прогон недостижим.
- [X] T043 [P] `ruff check src tests migrations` — 0 замечаний.
- [X] T044 Полный прогон `pytest -q` — **708 passed, 11 deselected** (было 681 — F8.3 freeze — + 27
  новых; `deselected` — те же 11 тестов с маркером `slow`, не гейтящие MR, что и до этой фичи,
  отдельная команда `pytest -m slow`, не запускалась в рамках этого окна). 0 failed, 0 skip.
- [X] T045 `quickstart.md` — автоматическая часть покрыта тем же прогоном (`test_migration_0010_*`
  делает `upgrade → downgrade → upgrade` реально, не только описательно); ручная проверка обратной
  совместимости (`pytest tests/test_capture_load.py -k legacy`) — легаси-тесты внутри общего
  прогона зелёные. Read-only приёмка на бою — вне этой сессии (нет токена записи), остаётся за
  владельцем сервиса после деплоя (см. quickstart.md → «Приёмка на бою»).
- [X] T046 `docs/handoff/016-freeze.md` написан — см. файл.

**Checkpoint**: инкремент готов к `/speckit-verify` + `/speckit-review` на свежей заморозке.

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (T001)**: без зависимостей.
- **Foundational (T002–T010)**: зависит от T001, блокирует US1/US2/US3 полностью.
- **US1 (T011–T026)**: зависит только от Foundational — независим от US2/US3.
- **US2 (T027–T034)**: зависит только от Foundational — независим от US1 содержательно (тестовые
  данные заводятся напрямую в БД через `seed_versions`, не через приёмный путь US1), но T030
  (расширение `seed_versions`) полезно синхронизировать по коммиту с T022 (оба правят
  `fixtures_capture.py`, разные функции — конфликт маловероятен, но не параллелить вслепую).
- **US3 (T035–T040)**: зависит только от Foundational — тестовые данные тоже через `seed_versions`
  (T030) либо через приёмный путь US1 (T011–T026), если тот уже готов.
- **Phase 6 (T041–T046)**: зависит от завершения US1 **и** US2 **и** US3.

### Parallel Opportunities

- T004, T005, T006, T007 — разные классы/файлы модели, независимы.
- T009, T010 — разные тестовые файлы/проверки над результатом Foundational.
- T022, T023, T024, T025, T026 — разные тестовые артефакты одной истории, координируются только
  через T011–T021 (реализацию), которая должна быть готова первой.
- T030, T031 — разные функции одного файла (`fixtures_capture.py`), независимы по содержанию.
- T032, T033, T034 — разные тестовые функции/файлы.
- T037, T038, T039, T040 — разные тестовые функции одного файла.
- US1 (T011–T026) и US2 (T027–T034) могут вестись параллельно двумя разработчиками сразу после
  Foundational.

---

## Implementation Strategy

### MVP First

1. T001–T010 (Setup + Foundational) — схема и типы.
2. T011–T026 (US1) — приём и чексуммы: закрывает самую критичную зависимость (Э1-А ФинПлана).
3. **STOP and VALIDATE**: `pytest tests/test_capture_load.py tests/unit/test_capture_payload.py -q`
   зелёный, легаси-golden не тронут.

### Incremental Delivery

1. Foundational → US1 (MVP: приём принимает и хранит меру) → US2 (аудит удаления не врёт) → US3
   (потребитель видит меру на чтении) → Phase 6 (гейт документации + сквозная проверка).

### Остановка перед `/speckit-implement`

По брифу окна: после этого файла сессия останавливается и ждёт подтверждения переключения на
Sonnet 5 / Medium, прежде чем выполнять T001–T046.

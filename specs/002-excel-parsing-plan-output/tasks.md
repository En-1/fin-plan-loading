# Tasks: Парсинг и валидация Excel «План выпуска» (F3)

**Input**: `spec.md`, `plan.md`, `research.md`, `data-model.md`

**Tests**: включены (spec.md FR-012 требует синтетические фикстуры; SC-001..004 верифицируются тестами).

## Phase 1: Setup

- [x] T001 Добавить `openpyxl` в `requirements.txt` (пиннутая версия, как остальные зависимости) с
      комментарием-обоснованием (Clarifications Q2 spec.md)
- [x] T002 Создать пакет `src/app/planning/` (`__init__.py`, `models.py`, `layouts.py`, `parser.py`)

## Phase 2: Foundational — payload-модели и словарь раскладки

**Purpose**: типы данных и справочные константы, нужные обеим раскладкам

- [x] T003 [P] `PlanOutputRow`/`BatchMeta`/`ParsingError` (dataclasses) в `src/app/planning/models.py`
      по `data-model.md`
- [x] T004 [P] Словарь месяцев (Январь..Декабрь → 1..12) и структура раскладки (`layouts.py`):
      разбор блоков годового файла (заголовок/группы/подытог/разделитель) и плоской оперативной

**Checkpoint**: типы готовы — можно писать тесты и реализацию обеих раскладок

## Phase 3: User Story 1 — годовой план (P1) 🎯 MVP

**Goal**: парсинг блочной раскладки → payload без агрегатов

**Independent Test**: синтетический годовой файл (несколько блоков + «ИТОГ» + подытоги + «Год») →
payload без агрегатов, суммы совпадают построчно (spec.md US1).

### Tests for User Story 1

- [x] T005 [P] [US1] Хелпер генерации синтетического годового `.xlsx` (`openpyxl.Workbook`) в
      `tests/fixtures_planning.py`: ≥2 блока-направления (включая один обычный + блок «ИТОГ»), 5 групп,
      12 месяцев, подытог, столбец «Год»
- [x] T006 [P] [US1] Тест `test_parse_annual_happy_path` в `tests/unit/test_planning_parser.py`:
      payload содержит только листовые ячейки; агрегаты (ИТОГ/подытог/Год) — 0 строк; `period`/`mass_g`
      верны (acceptance scenarios 1-2 US1)

### Implementation for User Story 1

- [x] T007 [US1] Реализовать разбор годовой раскладки в `parser.py`: обход блоков по позиции заголовка
      (направление в `A`, месяцы в `D..O`), пропуск блока «ИТОГ» и строк-подытогов (пустой `A`),
      игнор столбца «Год»
- [x] T008 [US1] Формирование `period`/`mass_g`/`direction_code`/`analytic_group_code` для каждой
      листовой ячейки (round 2 знака, day=01, год из параметра)

**Checkpoint**: US1 работает независимо — синтетический годовой файл даёт корректный payload

---

## Phase 4: User Story 2 — оперативный план (P2)

**Goal**: парсинг плоской раскладки → payload с `direction=«Итого»`, `as_of` в метаданные

**Independent Test**: синтетический оперативный файл (баннер «По заявкам», «На ДД.ММ») → payload с
`direction_code=«Итого»` во всех строках, баннер отсутствует, `as_of` в `BatchMeta` (spec.md US2).

### Tests for User Story 2

- [x] T009 [P] [US2] Хелпер генерации синтетического оперативного `.xlsx` в
      `tests/fixtures_planning.py`: ≥2 группы × 2-3 месяца, баннер «По заявкам», «На ДД.ММ»
- [x] T010 [P] [US2] Тест `test_parse_operational_happy_path`: `direction_code=«Итого»` во всех
      строках; баннер не попадает в payload; `BatchMeta.as_of` = дата из «На ДД.ММ» + год-параметр
      (acceptance scenarios 1-3 US2)

### Implementation for User Story 2

- [x] T011 [US2] Реализовать разбор оперативной раскладки в `parser.py`: месяцы в строке шапки, метка
      группы в первом столбце, `direction_code` фиксировано `«Итого»`
- [x] T012 [US2] Извлечение `as_of` из ячейки «На ДД.ММ» (день/месяц из текста, год — параметр
      загрузки, PR-ASOF); баннер «По заявкам» игнорируется при чтении (не копируется никуда)

**Checkpoint**: US1 и US2 работают независимо; общий `PlanOutputRow`/`BatchMeta` контракт не нарушен

---

## Phase 5: User Story 3 — детерминированный отказ (P1)

**Goal**: битые файлы дают понятный отказ, не частичный payload

**Independent Test**: набор синтетических «битых» файлов → каждый даёт `ParsingError` с координатами;
0 частичных payload (spec.md US3, SC-002).

### Tests for User Story 3

- [x] T013 [P] [US3] Тест `test_parse_rejects_non_numeric_mass`: текст вместо числа массы →
      `ParsingError` с `sheet`/`row`/`column`
- [x] T014 [P] [US3] Тест `test_parse_rejects_unrecognized_month_header`: нераспознанный заголовок
      месяца (в т.ч. опечатка «Сентбярь», см. research.md) → структурный отказ до чтения данных
- [x] T015 [P] [US3] Тест `test_parse_rejects_duplicate_dimension_tuple`: одинаковый кортеж 5 измерений
      дважды с разными `mass_g` в одном файле → отказ (не берётся первое/последнее значение)
- [x] T016 [P] [US3] Тест `test_parse_empty_cell_is_absence_not_zero`: пустая ячейка на пересечении
      группы/месяца → строки в payload нет (PR-EMPTY), в отличие от явного `0`

### Implementation for User Story 3

- [x] T017 [US3] Валидация типа ячейки массы (число/пусто/иное) в `parser.py` — отказ с координатами
      при нечисловом непустом значении
- [x] T018 [US3] Валидация заголовков месяцев по точному словарю (T004) — отказ до чтения данных при
      нераспознанном/отсутствующем заголовке
- [x] T019 [US3] Проверка дублей кортежа 5 измерений внутри одного вызова парсера (набор уже
      встреченных кортежей) — отказ при повторе

**Checkpoint**: все 3 user story покрыты; SC-001..SC-003 подтверждены тестами

---

## Phase 6: Polish

- [x] T020 [P] Тест `test_planning_package_has_no_web_imports`: статическая проверка (`ast`/`grep`),
      что `src/app/planning/` не импортирует `fastapi`/`sqlalchemy` (SC-004, FR-010)
- [x] T021 Прогнать `ruff check src tests` и `pytest -q` (в контейнере или venv-fallback — см. память
      `fin-plan-loader-workflow`)
- [ ] T022 Обновить `docs/roadmap.md` (F3 — статус выполнен) и память проекта после коммита

## Dependencies & Execution Order

- Setup (T001-T002) → Foundational (T003-T004) → US1/US2/US3 могут идти параллельно (общий
  `models.py`/`layouts.py` не меняется параллельно разными user story — T003/T004 делаются один раз).
- Внутри каждой user story: тесты пишутся и падают ДО реализации (T005-T006 до T007-T008; т.д.).
- Polish (T020-T022) — после всех user story.

## Notes

- Файлы `parser.py`/`layouts.py`/`models.py` — общие для всех user story; после Foundational каждая
  US добавляет свою ветку логики в тот же `parser.py` (годовая/оперативная функции разделены явно,
  конфликтов на уровне функций не возникает).
- Реальные файлы `U:\...` в тестах не используются (Clarifications Q3) — только синтетические,
  сгенерированные `tests/fixtures_planning.py`.

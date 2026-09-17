# Quickstart: проверки F11.1 (мера «Масса в чистоте» + плоская форма плана выпуска)

**Feature**: 014-mass-fine-measure | **Date**: 2026-09-16

Докера нет — все проверки в venv с версиями, пиннутыми в CI: `sqlalchemy 2.0.36`, `ruff 0.7.1`,
`pytest 8.3.3`, `alembic 1.13.3`, `greenlet` вручную на Python 3.13.

## Локальные проверки

```bash
.venv/Scripts/python.exe -m pytest -q
```

```bash
.venv/Scripts/python.exe -m ruff check src tests
```

Прицельно по этапу:

```bash
.venv/Scripts/python.exe -m pytest -q tests/unit/test_planning_parser.py tests/unit/test_planning_template.py tests/unit/test_planning_writer.py tests/test_plan_output_load.py tests/test_plan_output_template.py tests/test_schema_plan_output.py tests/test_migration_0008_mass_fine_measure.py
```

## Миграция: upgrade → downgrade → upgrade (обязательное условие готовности)

```bash
.venv/Scripts/python.exe -m alembic upgrade head
.venv/Scripts/python.exe -m alembic downgrade -1
.venv/Scripts/python.exe -m alembic upgrade head
```

Автотестом (не только вручную) — см. паттерн существующих `test_migration_000N_*.py`.

## SQLite не воспроизводит MS SQL — что именно перепроверить компиляцией под mssql

Задача не меняет ни `DROP CONSTRAINT`, ни `ALTER COLUMN` (только `ADD COLUMN` nullable — не
задета известная грабля), но сама проверка обязательна процессом брифа. Скомпилировать и
визуально сверить DDL/DML новой миграции под диалектом MS SQL, не выполняя на бою:

```bash
.venv/Scripts/python.exe -c "
from sqlalchemy.schema import AddColumn, CreateColumn
from sqlalchemy import Column, Numeric
from sqlalchemy.dialects import mssql
col = Column('mass_fine_g', Numeric(18, 2), nullable=True)
print(str(CreateColumn(col).compile(dialect=mssql.dialect())))
"
```

Ожидаемо: `mass_fine_g NUMERIC(18, 2) NULL` — без `DEFAULT`, без `NOT NULL`. Если вывод отличается
— миграция ветвится по диалекту, чего этот шаг сегодня не предполагает (research.md R6); если
ветвление всё же понадобилось, здесь фиксируется, что именно и почему.

Второе место, требующее той же дисциплины, — новая проверка `0 ≤ mass_fine_g ≤ mass_g` в
`writer.build_write_payload`: она читает уже загруженные в Python значения строки (не строит SQL
сама), поэтому диалект здесь не участвует — отметить в вердикте `/speckit-verify`, что это
намеренно, не пропуск.

## Что именно доказывают тесты

| Проверка | Файл | Что доказывает |
|---|---|---|
| Схема: колонка `mass_fine_g`, seed меры и пары показателя | `tests/test_schema_plan_output.py`, новый `test_migration_0008_*.py` | состав колонок/мер совпадает с каноном; `upgrade→downgrade→upgrade` без ошибок |
| Годовой плоский «План выпуска»: обе меры в одной строке, пустая `mass_fine_g` → `NULL` | `tests/unit/test_planning_parser.py` | REQ-1/REQ-3, User Story 1 |
| Оперативный плоский «План выпуска»: без колонки направления, `direction_code` = «Итого» | `tests/unit/test_planning_parser.py` | REQ-3, User Story 2, research.md R3 (гранулярность не меняется) |
| Строка с заполненными измерениями и НИ ОДНОЙ мерой — пропущена, не в payload, не ошибка | `tests/unit/test_planning_parser.py` | REQ-4, formal-critera edge case |
| Файл, где все строки пропущены — отказ «без данных» | `tests/unit/test_planning_parser.py` | edge case data-model.md §8 |
| `mass_fine_g > mass_g`, `mass_fine_g < 0`, `mass_fine_g` без `mass_g` — три негативных случая, ноль строк записано | `tests/unit/test_planning_writer.py`, `tests/test_plan_output_load.py` | REQ-5, User Story 3 |
| Round-trip шаблон → заполнение → загрузка для обоих видов плана «Плана выпуска» | `tests/unit/test_planning_template.py`, `tests/test_plan_output_template.py` | REQ-3, критерий готовности брифа |
| Регрессия «Плана продаж»: валидный файл со всеми мерами даёт тот же результат; пустая по мерам строка теперь ТОЖЕ пропускается (документированное изменение, не регресс) | `tests/unit/test_planning_parser.py`, `tests/unit/test_planning_writer.py` | REQ-2 регресс, spec.md Clarifications |
| Регрессия «Плана остатков»/«Плана оборачиваемости» (блочная раскладка не тронута) | `tests/unit/test_planning_parser.py` | User Story 4 |
| Старый блочный годовой файл «Плана выпуска» — отклоняется существующим классом ошибки | `tests/unit/test_planning_parser.py` | R9, Edge Cases spec.md |

## Число зелёных (заполняется по факту реализации, не предполагается)

«Одна команда — одно число» (CLAUDE.md): здесь фиксируется `было N базы + M новых = ИТОГО`,
тем же числом — в `tasks.md`, `docs/handoff/014-freeze.md` и обоих вердиктах гейтов. Состав
`skip` (если появится) называется по имени теста и условию.

## Перед первой загрузкой (релизный гейт принципа I)

`docs/consumer-guide.md` и `register-contract.md` (через дельту `contracts/register-contract-delta-v1.5.0.md`)
обновляются ДО того, как любая боевая загрузка впервые заполнит `mass_fine_g` более чем одним
сентинельным значением. Проверка этого условия — часть `/speckit-review` (документ ссылается на
предмет 6 брифа), не отдельная задача.

## Приёмка на бою — делает планирующий контур, не это окно

Токен, curl-сценарии, сверка состояния БД read-only каналом `mssql` — вне полномочий фиче-чата
(см. бриф окна, раздел «Приёмку на бою делает планирующий чат»). Здесь оставляются внятные коды
ошибок и не выдаётся зелёный SQLite за проверенное поведение MS SQL.

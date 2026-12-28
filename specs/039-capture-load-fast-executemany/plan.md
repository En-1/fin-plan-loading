# Implementation Plan: Латентность `POST /capture/load` — синхронная вставка `fast_executemany`

**Branch**: `039-capture-load-fast-executemany` | **Date**: 2026-12-28 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/039-capture-load-fast-executemany/spec.md`;
бриф окна 037 (`docs/task-specs/037-capture-load-latency.task-spec.md`), F21, `[Δ]` высокий.

## Summary

Публикация захвата переводится на синхронное `pyodbc`-соединение в рабочем потоке: `publish_capture`
— sync-функция над sync-`Session`, роутер зовёт её через `run_in_threadpool`; строки вставляются
порциями `CHUNK_ROWS` одним `executemany` с `fast_executemany`, размеры параметров — из
метаданных `capture_row` (событие курсора). Переключатель `capture_load_writer`
(`fast_executemany` по умолчанию | `insertmanyvalues` — прежний механизм) с отказом старта на ином
значении; строка журнала с путём и длительностью; скрипт замера по HTTP; пункт pitfalls.
Контракт ответа, данные, схема и golden — без изменений. Доказательства эквивалентности — прежние
тесты load-пути на обоих положениях и сравнительный тест. Решения — [research.md](research.md),
контракт модулей — [contracts/capture-load-writer.md](contracts/capture-load-writer.md).

## Technical Context

**Language/Version**: Python 3.13 (`.venv`, `env -u PYTHONPATH .venv/bin/python`; докера нет).

**Primary Dependencies**: SQLAlchemy 2.0.36 (sync `mssql+pyodbc`), pyodbc 5.2.0, FastAPI 0.115
(`starlette.concurrency.run_in_threadpool`), pydantic-settings 2.6, httpx 0.27.2 (скрипт). Новых
зависимостей нет (Р-5).

**Storage**: MS SQL `app_fin_plan_db` — без изменений схемы, миграций нет. SQLite в тестах ≠ MS SQL:
слой `pyodbc` автотестами не исполняется, доказательство — живая публикация (В-1).

**Testing**: pytest; база 1122 passed / 0 failed / 11 deselected (`docs/handoff/038-freeze.md`,
`src/`/`tests/` с `2e578f4` не менялись); slow — 11 тестов `-m slow`, прогон на обоих положениях;
ruff чист. Golden `tests/golden/capture_write_payload_*` — без изменений; ожидания
`tests/test_capture_load.py` — без правок.

**Target Platform**: контур `fin-plan` (Linux, ODBC Driver 18).

**Performance Goals**: время ответа публикации на больших слепках меньше текущего (~1,7 мс/строка;
balances 388 580 строк → 660,9 с). «balances ≤ 2 мин» — цель, не обещание: критерий — замер
(скрипт + журнал), числа передаются планирующему чату.

**Constraints**: одна транзакция и один коммит (Р-1); контракт ответа прежний (Р-2); сверка и
идемпотентность прежние (Р-3); схема не трогается (Р-4); прежний путь остаётся (Р-6); другие
писатели не трогаются (Р-7); один sync-движок на процесс (Р-8); `.gitlab-ci.yml` не трогать;
цикл событий не блокировать; временные файлы — только `_scratch/`.

**Scale/Scope**: порция 5 000 строк в памяти; недельный набор — до ~390 тыс. строк / 6,7 МиБ.

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Принцип | Статус | Как соблюдён |
|---|---|---|
| I. Схема — контракт | ✅ | схема, состав колонок и HTTP-контракт публикации не меняются (FR-005, FR-009); `consumer-guide` не тронут |
| II. Единый путь записи | ✅ | пишет по-прежнему только сервис, через тот же эндпоинт и `publish_capture`; sync-движок — тот же аккаунт `fin_plan_app` и тот же `database_url` |
| III. Write-safety | ✅ | одна транзакция «всё или ничего» с единственным коммитом (FR-001); идемпотентность и гонка — прежние (FR-006); аудит — заголовок версии прежний; golden на write-payload не меняется; `[Δ]`-путь прикрыт сравнительным тестом (FR-007), переключателем отката (FR-004) и отказом без тихой подмены (FR-008) |
| IV. Сверка с источником | ✅ | сверка в Python попутно с разбором, второго прохода нет (FR-006, Р-3) |
| V. Схема — миграцией | ✅ | миграций нет |
| VI. Идентичность внешняя | ✅ | гард роутера не меняется, автор — из токена |
| VII. Секретов нет | ✅ | новых секретов нет; URL БД и токен в журнал и ответ не попадают (FR-010, FR-011) |

Нарушений нет; Complexity Tracking пуст.

## Project Structure

### Documentation (this feature)

```text
specs/039-capture-load-fast-executemany/
├── plan.md              # этот файл
├── research.md          # Phase 0: маршрут SQLAlchemy, размеры параметров, пул, тест-среда
├── data-model.md        # Phase 1: схема без изменений; настройка, движок, строка журнала
├── quickstart.md        # Phase 1: ручная проверка на контуре с MS SQL
├── contracts/
│   └── capture-load-writer.md  # внутренний контракт модулей (HTTP-контракт прежний)
└── tasks.md             # Phase 2 (/speckit-tasks)
```

### Source Code (repository root)

```text
src/
├── app/
│   ├── config.py                      # + capture_load_writer: Literal[...]
│   ├── capture/
│   │   ├── insert_sizes.py            # НОВЫЙ: capture_param_sizes + слушатель before_cursor_execute
│   │   └── writer.py                  # publish_capture → sync над Session; журнал с путём/длительностью
│   └── routers/
│       └── capture.py                 # Depends(get_capture_session) + run_in_threadpool
├── db/
│   └── session.py                     # get_capture_engine / get_capture_session; reset_engine — оба
scripts/
└── measure-capture-load.py            # НОВЫЙ: HTTP-клиент замера
tests/
├── conftest.py                        # shared-cache SQLite на два движка; override get_capture_session
├── test_capture_load_writer_path.py   # НОВЫЙ: маршрутизация, отказ старта, эквивалентность, журнал, гонка
└── unit/
    └── test_capture_insert_sizes.py   # НОВЫЙ: список размеров + слушатель с фиктивным курсором
docs/
├── pitfalls.md                        # пункт fast_executemany — действующее состояние
└── deployment-profile.md              # переменная CAPTURE_LOAD_WRITER
```

**Structure Decision**: раскладка не меняется — новый код ложится в существующие модули
(`config`, `db.session`, `capture.writer`, `routers.capture`); один новый маленький модуль в
домене `capture` и один скрипт. Домен `capture` по-прежнему не импортирует FastAPI.

## Design Decisions (указатель)

| № | Решение | Где |
|---|---|---|
| R-1 | Оба положения на одном sync-ядре; переключатель — флаг движка + слушатель | research.md |
| R-2 | `fast_executemany=True` на sync `mssql+pyodbc` → один `executemany` на порцию (проверено по исходникам 2.0.36) | research.md |
| R-3 | Размеры параметров — событие курсора по типам колонок (SQLAlchemy на этом пути `setinputsizes` не ставит) | research.md, contracts §4 |
| R-4 | Пул sync-движка `pool_size=1, max_overflow=1` | research.md |
| R-5 | Переключатель — `Literal` в `Settings`; переменная `CAPTURE_LOAD_WRITER` | research.md, contracts §1 |
| R-6 | Строка журнала — расширение INFO `writer.py:249` путём и длительностью | research.md, contracts §3 |
| R-7 | Тест-среда: in-memory SQLite с shared cache на async- и sync-движок (зонд 28.12) | research.md |
| R-8 | Скрипт замера на httpx; токен из окружения | research.md, contracts §6 |

## Complexity Tracking

> Пусто: нарушений конституции нет. Осознанные отклонения от буквы брифа — в
> [spec.md](spec.md), Clarifications (A-1, A-3, гонка-тест, CI-строка в бэклоге).

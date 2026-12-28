# Tasks: Латентность `POST /capture/load` — синхронная вставка `fast_executemany` (039)

**Input**: Design documents from `/specs/039-capture-load-fast-executemany/`

**Prerequisites**: plan.md, spec.md, research.md, data-model.md, contracts/capture-load-writer.md,
quickstart.md — все на месте.

**База**: код `2e578f4`; самотест `1122 passed / 0 failed / 11 deselected`
(`docs/handoff/038-freeze.md`), базовый прогон не повторяется. Проверки — в `.venv`:
`env -u PYTHONPATH .venv/bin/python -m pytest -q`, `… -m ruff check src tests`. Один пишущий
делегат на дерево; во время фонового прогона тестов дерево не править.

**Tests**: заказаны брифом (П.3, REQ-2/5/6/7) — тесты идут перед реализацией своей фазы.

**Organization**: фазы — по user stories спеки; порядок исполнения последовательный (один
делегат), `[P]` показывает лишь независимость файлов.

## Format: `[ID] [P?] [Story] Description`

---

## Phase 1: Setup

Проект существует; настроек не нужно. Миграций нет (Р-4), зависимостей нет (Р-5), `.gitlab-ci.yml`
не трогается.

- [x] T001 Зафиксировать в задачах точку входа: `git merge-base --is-ancestor 2e578f4 HEAD` истинно;
  `git diff --stat 2e578f4..HEAD -- src tests` пуст (сделано оркестратором 28.12, HEAD `41a121c`).

**Checkpoint**: дерево чистое, `.specify/feature.json` → `specs/039-capture-load-fast-executemany`.

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: переключатель, движок, размеры параметров и тестовая среда — до перевода ядра.

**Tests first**

- [x] T002 [P] Создать `tests/unit/test_capture_insert_sizes.py` (REQ-5, FR-003): (а) скомпилировать
  `insert(CaptureRow).values(**{k: row[k] for k in sorted(row)})` под
  `sqlalchemy.dialects.mssql.pyodbc.dialect()` — строка `row` несёт `channel=None`,
  `contractor_ref=None`, короткую `grain`; `capture_param_sizes(compiled, dialect)` даёт список из
  28 кортежей (по числу `?`), порядок — `compiled.params.keys()`; для `channel` —
  `(pyodbc.SQL_WVARCHAR, 30, 0)`, `analytic_group_name` — `(SQL_WVARCHAR, 150, 0)`,
  `qty_pcs` — `(SQL_DECIMAL, 18, 3)`, `cost_rub` — `(SQL_DECIMAL, 18, 2)`, `series_ref` —
  `(SQL_BINARY, 16, 0)`, `period` — `SQL_TYPE_DATE`, `use_flag` — `SQL_BIT`, `row_no` —
  `SQL_INTEGER`; (б) слушатель `before_cursor_execute` с фиктивным курсором (записывает аргумент
  `setinputsizes`): `executemany=True` + `context.isinsert=True` +
  `context.compiled` = INSERT `capture_row` → вызван ровно с списком (а); `executemany=False` →
  не вызван; INSERT другой таблицы (`capture_batch`) → не вызван; курсор без `setinputsizes` →
  no-op без исключения. Импорт `app.capture.insert_sizes` — RED до T003.
- [x] T003 [P] Создать `tests/test_capture_load_writer_path.py` (REQ-6): (а) параметризованный
  `test_switch_routes_engine`: для `(fast_executemany → True, insertmanyvalues → False)` —
  `get_capture_engine()` при `database_url="mssql+pyodbc://u:p@h/db?driver=X"` (monkeypatch env
  `DATABASE_URL`, `CAPTURE_LOAD_WRITER`; `reset_engine()` до и после) даёт
  `engine.dialect.fast_executemany is <flag>` и `use_insertmanyvalues_wo_returning is (not flag)`;
  соединение не открывается (движок ленивый); (б)
  `test_invalid_writer_refuses_startup`: `Settings(database_url="sqlite://",
  capture_load_writer="bogus")` → `pydantic.ValidationError`, строка ошибки содержит
  `capture_load_writer`; через env `CAPTURE_LOAD_WRITER=bogus` + `get_settings()` — то же.
  RED до T004/T005.

**Implementation**

- [x] T004 В `src/app/config.py` добавить поле `capture_load_writer: Literal["fast_executemany",
  "insertmanyvalues"] = "fast_executemany"` с комментарием: назначение, переменная
  `CAPTURE_LOAD_WRITER`, откат сменой окружения и рестартом, иное значение — отказ старта
  (FR-004). Стиль комментариев — как у `capture_purge_chunk_rows`.
- [x] T005 Создать `src/app/capture/insert_sizes.py` (FR-003, contracts §4):
  `capture_param_sizes(compiled, dialect) -> list[tuple]` — по `compiled.params.keys()` берёт
  `compiled.binds[name].type.dialect_impl(dialect)` и отображает по таблице research R-3 (`String` →
  `(SQL_WVARCHAR, length, 0)`, `Numeric` → `(SQL_DECIMAL, precision, scale)`, `_Binary`/`LargeBinary`
  → `(SQL_BINARY, length, 0)`, `Date` → `SQL_TYPE_DATE`, `Boolean` → `SQL_BIT`, `Integer` →
  `SQL_INTEGER`; порядок проверок — Boolean/Numeric/Date до Integer); неизвестный тип —
  `TypeError` с именем типа (не молча). `bind_capture_param_sizes(engine)`: слушатель
  `before_cursor_execute` — условия из T002(б); модульная docstring объясняет, почему SQLAlchemy
  здесь размеры не ставит (research R-3) и ловушку `NULL` в первой строке.
- [x] T006 В `src/db/session.py` добавить `_coerce_sync_url` (обратное `_coerce_async_url`:
  `mssql+aioodbc → mssql+pyodbc`, `sqlite+aiosqlite → sqlite`, иначе как есть), кэш `_capture_engine`,
  `get_capture_engine()` (правила построения — contracts §2; `fast_executemany=True` только для
  `mssql+pyodbc`; слушатель — только на `fast_executemany`; SQLite — `StaticPool` +
  `check_same_thread=False`), `get_capture_session()` — async-генератор, yield sync `Session`,
  `finally: session.close()`; `reset_engine()` сбрасывает и dispose'ит sync-движок. Модульная
  docstring — дополнить абзацем про второй, синхронный движок (кто им пользуется и почему).
- [x] T007 В `tests/conftest.py`: `_make_sqlite_engine()` — in-memory SQLite с shared cache
  (`sqlite+aiosqlite:///file:<uuid>?mode=memory&cache=shared&uri=true`, `StaticPool`,
  `check_same_thread=False`, `PRAGMA foreign_keys=ON`); новая `_make_capture_engine(url)` —
  sync-движок на том же `<uuid>` (`sqlite:///file:<uuid>?…`, `StaticPool`, `check_same_thread=False`,
  `PRAGMA foreign_keys=ON`); в `_asgi_client` добавить
  `app.dependency_overrides[get_capture_session]` синхронной `sessionmaker` на sync-движке;
  dispose sync-движка там же, где async. Ожидания тестов не менять.

**Checkpoint**: `pytest -q tests/unit/test_capture_insert_sizes.py tests/test_capture_load_writer_path.py`
зелёный; `pytest -q tests/test_capture_load.py` ЗДЕСЬ ещё зелёный (ядро не тронуто) — прогнать
точечно, не полный набор.

---

## Phase 3: User Story 1 - Большая публикация отвечает быстрее (Priority: P1) 🎯

**Goal**: публикация идёт через синхронное ядро в рабочем потоке; данные и ответ прежние.

**Independent Test**: `tests/test_capture_load.py` (60 функций) зелёный без правки ожиданий;
сравнительный тест двух положений зелёный.

### Tests for User Story 1

- [x] T008 [US1] Дополнить `tests/test_capture_load_writer_path.py`: (а) `test_same_file_both_paths_same_data`
  (REQ-2, FR-007): один и тот же `make_capture(...)` публикуется дважды — в двух свежих БД
  (две пары fixtures или `reset_engine` + новая база), при `CAPTURE_LOAD_WRITER=fast_executemany`
  и `=insertmanyvalues`; сравнить строки `capture_row` по `row_no` (все колонки, кроме
  `capture_id`), заголовок версии (все поля, кроме `capture_id`, `loaded_at`), тело ответа 201
  (кроме `capture_id`, `loaded_at`); (б) `test_publication_log_names_path_and_duration` (REQ-7,
  FR-010): `caplog.at_level("INFO", logger="fin_plan.capture.writer")`, после публикации —
  одна запись `Опубликована версия захвата` содержит `путь=fast_executemany`,
  `grain=<зерно>`, `строк=<n>`, `длительность=`; при `CAPTURE_LOAD_WRITER=insertmanyvalues` —
  `путь=insertmanyvalues`; (в) `test_race_resolves_to_winner` (REQ-4, FR-006): в БД заранее
  вставлен заголовок `(as_of, grain)` с тем же отпечатком; `writer.find_capture_version`
  monkeypatch'ен: первый вызов → `None`, дальше — настоящий; публикация → `IntegrityError` на
  flush → rollback → повтор даёт `200` с `capture_id` победителя; строк в регистре нет
  (0 `capture_row`), заголовок один;  (г) `test_loop_is_not_blocked`: `monkeypatch.setattr("app.routers.capture.publish_capture",
  обёртка)` — обёртка делает `time.sleep(0.2)` и зовёт настоящую функцию (она уже в рабочем
  потоке); в тесте `await asyncio.gather(client.post(LOAD_URL, …), _tick())`, где `_tick` 20 раз
  делает `await asyncio.sleep(0.01)` и считает итерации; утверждение: ответ 201 и счётчик ≥ 10
  (при блокировке цикла sleep в потоке заморозил бы тики — счётчик был бы ~1).

### Implementation for User Story 1

- [x] T009 [US1] `src/app/capture/writer.py`: `publish_capture`, `find_capture_version`,
  `load_known_group_codes` → sync над `sqlalchemy.orm.Session` (убрать `await`, `AsyncSession`);
  порядок операций, исключения, гонка — прежние (`writer.py:180-247`); вставка порции —
  `session.execute(insert(CaptureRow), rows)` без изменений; `perf_counter()` на входе;
  INFO-строка после коммита — точный формат contracts §3 (`путь=%s, длительность=%.3f с`,
  путь — `get_settings().capture_load_writer`); в ветке `except Exception` — `rollback`,
  `log.warning("Отказ публикации захвата: путь=%s, ошибка=%s", путь, type(exc).__name__)`, `raise`
  (детали — как сегодня, в лог, не в ответ); docstring модуля и функции — дополнить абзацем про
  синхронное ядро в рабочем потоке и почему (`mssql+aioodbc` + `fast_executemany` не работает,
  pitfalls). `build_capture_payload`, `payload_to_jsonable` и golden не трогать.
- [x] T010 [US1] `src/app/routers/capture.py`: в `load_capture` зависимость
  `session: Session = Depends(get_capture_session)` вместо `AsyncSession = Depends(get_session)`;
  вызов `await run_in_threadpool(publish_capture, session, document, stream,
  loaded_by=_loaded_by(user))`; docstring — одна фраза про рабочий поток; остальное (форма,
  422/409/200, `_accepted_to_jsonable`, строка журнала роутера) не менять.

**Checkpoint**: `pytest -q tests/test_capture_load.py tests/test_capture_load_writer_path.py
tests/unit` — зелёный; `ruff check src tests` чист; golden не изменились (`git status` чист по
`tests/golden/`, ожидания `tests/test_capture_load.py` не правились — `git diff --stat` по файлу
пуст). Коммит + push одной командой.

---

## Phase 4: User Story 2 - Откат переключателем (Priority: P1)

**Goal**: оба положения доказаны на объёме; откат — смена окружения.

**Independent Test**: slow-набор зелёный на обоих положениях; T003(а) и T008(а) зелёные.

- [x] T011 [US2] Прогнать объёмный набор на обоих положениях и записать числа:
  `env -u PYTHONPATH CAPTURE_LOAD_WRITER=fast_executemany .venv/bin/python -m pytest -q -m slow`
  и то же с `CAPTURE_LOAD_WRITER=insertmanyvalues` — оба зелёные, число одинаково (11); замеры
  `[замер] … полный приём через эндпоинт` перенести в заморозку (SQLite — не показатель для MS SQL).

**Checkpoint**: числа slow — в `docs/handoff/037-freeze.md`.

---

## Phase 5: User Story 3 - Замер для планирующего чата (Priority: P2)

**Goal**: владелец/планирующий чат замеряет время ответа скриптом; переменная задокументирована.

- [x] T012 [US3] Создать `scripts/measure-capture-load.py` (FR-011, contracts §6): docstring с
  командой запуска и назначением; `argparse` (`--url`, `--meta`, `--rows`, `--token-env`
  (default `CAPTURE_LOAD_TOKEN`), `--timeout` (default 900)); `httpx.Client`, multipart
  `files={"meta": (имя, байты, "application/json"), "rows": (имя, байты, "application/gzip")}`,
  заголовок `Authorization: Bearer …` из переменной окружения; печатает код, elapsed (с, 3 знака),
  `capture_id`, `created`, `row_count`; 4xx/5xx — тело; отсутствие токена — понятный выход с кодом 2
  без печати секрета; `sys.exit` код = 0 при 200/201, 1 иначе. В pytest/CI не включать (имя не
  `test_*`, вне `tests/`).
- [x] T013 [US3] В `docs/deployment-profile.md` в раздел переменных добавить `CAPTURE_LOAD_WRITER`
  (значения, default, отказ старта на ином значении, откат = смена + рестарт) и фразу, что на бой
  она попадает через `render_env` (`.gitlab-ci.yml`) — строка там вне окна 037 (бэклог).

**Checkpoint**: `env -u PYTHONPATH .venv/bin/python scripts/measure-capture-load.py --help` печатает
usage; ruff чист по `scripts/` (если `scripts/` входит в проверку ruff).

---

## Phase 6: User Story 4 - Данные и контракт не изменились (Priority: P2)

**Goal**: прежние ожидания без правок; golden без изменений; миграций нет.

- [x] T014 [US4] Доказать инварианты: `git diff --stat 2e578f4..HEAD -- tests/golden migrations
  web docs/consumer-guide.md` пуст; `git diff --stat -- tests/test_capture_load.py` пуст (файл не
  правился); `pytest -q tests/test_capture_load.py` зелёный (число — как в базе); сравнительный
  тест T008(а) зелёный.

---

## Phase 7: Polish & Cross-Cutting Concerns

- [x] T015 Обновить пункт `docs/pitfalls.md:51-57` про `fast_executemany` (FR-012): действующее
  состояние — на `mssql+aioodbc` не работает (причина та же); работает через синхронное
  соединение `pyodbc` в рабочем потоке (`capture/writer.py` + `db/session.get_capture_engine`),
  переключатель `CAPTURE_LOAD_WRITER`; добавить вторую ловушку — размеры параметров выводятся
  pyodbc из первой строки массива (`NULL`/короткая строка → «String data, right truncation»),
  лечится `setinputsizes` по типам колонок (`capture/insert_sizes.py`), SQLAlchemy на этом пути их
  не ставит. Указатель в `AGENTS.md` («Грабли») дополнить одной строкой про размеры параметров.
- [x] T016 Полный прогон одним числом (фоном с логом, дерево не трогать):
  `env -u PYTHONPATH .venv/bin/python -m pytest -q` → `N passed / 0 failed / 0 skipped / 11
  deselected`; состав прироста назвать: `1122 базы + M новых`; `ruff check src tests` чист;
  `cd web && npm test` — фронт не тронут, число по ссылке на заморозку 033/038 (191 pass).
- [ ] T017 Обновить `tasks.md` (отметить `[x]`) и написать заморозку `docs/handoff/037-freeze.md` по
  шаблону `templates/handoff-template.md` (БАЗА `c033e7f`, SHA, числа, skip по имени, состав
  прироста, «слой pyodbc автотестами не покрыт», uncovered: race в MS SQL, лаг ответа).
  Затем гейты `speckit-verify` + `speckit-review` через `speckit-gate-loop`.

---

## Dependencies & Execution Order

- **Phase 2 → 3**: T009/T010 зависят от T004–T007 (настройка, движок, слушатель, фикстуры).
- **Phase 3 → 4/5**: T011 использует ядро; T012/T013 независимы от ядра, но выполняются после
  Checkpoint Phase 3 (один делегат, последовательные правки).
- **Phase 7**: T015–T017 — после зелёного Phase 3–6.

### Within Each Story

- Тесты (T002/T003/T008) пишутся первыми и краснят до реализации своей фазы (импорт/значение).

## Implementation Strategy

- Последовательно, один пишущий делегат (`coder-deep`): Phase 2 (T004–T007) → Phase 3 (T009–T010)
  → Commit + push → Phase 4–6 (прогоны, скрипт, документация) → Commit + push → Phase 7.
- Точечные прогоны на фазах; полный прогон — один раз (T016), фоном с логом.
- Лимит делегата 80 итераций: фиксировать пачками (после Phase 3 и после Phase 6), коммит + push
  сразу после проверок.

---

## Notes

- Зонды и одноразовые скрипты — только `_scratch/` (`/opt/data/workspace/_scratch/`), не в
  `src/`/`tests/`.
- Прежние ожидания `tests/test_capture_load.py` не правятся; golden не меняются; миграций нет.
- Отклонения от брифа и расхождения — в `spec.md` (Clarifications) и `docs/backlog.md`.

# Вердикт гейта — окно `037` / фича `039` «латентность `POST /capture/load` — синхронная вставка `fast_executemany`»

> Канон — `standarts/templates/gate-verdict-template.md`; при расхождении главнее канон.

## Круг 1 — АКТУАЛЬНЫЙ ВЕРДИКТ

verdict: **PASS**
commit: `2859344` (последний код-коммит; прогон — на рабочем дереве `af91030` = `2859344` + один
docs-only коммит: заморозка `docs/handoff/037-freeze.md`, `docs/pitfalls.md`,
`docs/deployment-profile.md`, `AGENTS.md` — указатель граблей, `specs/039/tasks.md`)
base: `c033e7f`
предыдущий круг: нет — круг 1
gate: `скилл speckit-verify (Hermes) → делегат verifier · маршрут review (custom:aigw · glm-5.4@Finotdel2_GLM · reasoning high)`
run: `2026-12-28`, область — инкремент `c033e7f..2859344` (диф `037-r1-verify.patch`,
sha256 `ec01097f1932…`, read-only; после возврата делегата — та же сумма, дерево чистое)
вне предмета: `41a121c` `docs: записка ротации 28.12`, `69fc1ff` `docs: F21 — В-1 решён`,
`4c53836` `docs: §6`, `9689731` `docs: бриф 037` — docs до старта окна; `.specify/feature.json`
suite: `1144 passed / 0 failed / 0 errors / 0 skipped` — `LD_LIBRARY_PATH=/opt/data/workspace/_env/finplan-odbc/lib
env -u PYTHONPATH .venv/bin/python -m pytest -q -p no:cacheprovider` (1366,96 с; заморозка — то же
число за 1193 с); `-m slow` — `11 passed` на `CAPTURE_LOAD_WRITER=fast_executemany` и `11 passed` на
`=insertmanyvalues`; линт и типы — `ruff check src tests` → All checks passed!

### Ограничения утверждения

- **Слой `pyodbc` автотестами не исполняется** (SQLite его не воспроизводит): `fast_executemany`,
  `setinputsizes` на живом курсоре, `QueuePool(1/1)`/`pre_ping`, гонка под `UNIQUE` на MS SQL,
  боевой URL с Driver 18, лаг «коммит → ответ». Доказательство — первая живая публикация (В-1),
  откат — `CAPTURE_LOAD_WRITER=insertmanyvalues`.
- `skip`: 0; `11 deselected` — маркер `slow` (addopts `-m 'not slow'`), прогнаны отдельно.
- Внешние данные: набор от них не зависит (BI-источник не трогается).
- `ruff` по каталогу `scripts/` целиком не чист — 5 замечаний в доинкрементном
  `measure-spec-split.py`; `measure-capture-load.py` чист; в CI `scripts/` не линтится.
- Проверено зондами (вне набора, `_scratch/gates/037/probe_*.py`): неблокировка цикла, маршрут
  `fast_executemany` на ленивом движке `mssql+pyodbc`, отказ пути → 500 + одна WARNING,
  `positiontup == compiled.params.keys()`.

## must_fix

пусто

## deferred

- **V-1 (should_fix)** `tests/test_capture_load_writer_path.py` `test_loop_is_not_blocked` — тест
  пустой: `ticks` читается после `gather`, когда все итерации завершены; при блокирующей подмене
  `run_in_threadpool` утверждение проходит. Фикс — фиксировать `ticks` на момент конца публикации.
  → `docs/backlog.md`.
- **V-2 (should_fix)** FR-008 (500 + WARNING с путём, без подмены механизма) — без автотеста,
  подтверждён зондом; однострочный тест через monkeypatch `_verify_structure`. → `docs/backlog.md`.
- **V-3** Диапазон дифа гейта `c033e7f..2859344` не содержит docs-доставщики П.6/FR-004 из
  `af91030` (pitfalls, deployment-profile, AGENTS.md, tasks.md) — проверены по рабочему дереву;
  гейт review получает `c033e7f..af91030`.
- **V-4 (nit)** Комментарий юнит-теста про «форма `context.compiled`» неточен (тест компилирует
  без dbapi — именованные `:param`, движок — `qmark`; для слушателя результат тот же). → бэклог.
- **V-5 (для планирующего чата)** «Отказ старта» на неверном значении — в `lifespan`
  (`app/main.py:33-34`): `import app.main` с `bogus` проходит, uvicorn — отказ. Положение отката —
  прежний механизм на новом sync-соединении (A-1), не прежний async-код.
- `scripts/measure-spec-split.py` — 5 замечаний ruff, до инкремента. → бэклог.

## Правки после `PASS`

пусто

## Критерии приёмки из спеки

| Критерий | Итог | Чем подтверждён |
|---|---|---|
| REQ-1 sync-ядро, один коммит, `pyodbc`+`fast_executemany` | PASS | `capture/writer.py:168-175, :238`; `routers/capture.py:190, :215-217`; `db/session.py:108-146`; исходники 2.0.36 `pyodbc.py:662-664, :721-724`; зонд: ленивый движок → `fast=True`, `_insertmanyvalues=None`, 28 `?`; зонд неблокировки — 19 тиков (0 при блокирующей подмене) |
| REQ-2 один файл — два пути — одни данные | PASS | `test_capture_load_writer_path.py:141-158, :174-184` — 28 колонок строк, заголовок без `capture_id`/`loaded_at`, тело 201; 22 passed на каждом положении |
| REQ-3 контракт ответа прежний | PASS | `git diff c033e7f..2859344 -- tests/test_capture_load.py tests/golden` пуст; `test_capture_load.py` 33/33 на двух положениях |
| REQ-4 идемпотентность, гонка, 422/409 | PASS | `test_race_resolves_to_winner` `:219-267`; `writer.py:193-195, :239-262`; зонд: повтор → 200 |
| REQ-5 размеры из метаданных модели | PASS | `capture/insert_sizes.py:51-94`; 9 passed; зонд `positiontup == params.keys()` 28/28/28; таблица свёрнута с `models.py:719-772` |
| REQ-6 переключатель, отказ старта | PASS | `config.py:68`; `db/session.py:120-146`; `test_switch_routes_engine[*]`, `test_invalid_writer_refuses_startup`; зонд `lifespan` с `bogus` → `ValidationError` |
| REQ-7 строка журнала | PASS | `capture/writer.py:191-192, :270-280`; 2 passed (caplog) |
| REQ-8 скрипт замера | PASS | `scripts/measure-capture-load.py:1-19, :91-97`; `--help`; `testpaths=["tests"]`, вне CI |
| REQ-9 pitfalls — действующее состояние | PASS | `docs/pitfalls.md:51-70`, `AGENTS.md:327` — сверка текста с кодом (docs) |

Принципы: III — один `commit()`, rollback на любой порции (зонд: 0 batch / 0 rows), golden без
изменений; миграций нет; `.gitlab-ci.yml`, `web/`, `consumer-guide`, `planning/`, `declared_inputs/`,
`requirements.txt` — диф пуст. Полный отчёт: `_scratch/gates/037/037-verify-report.md` (станция).

## Архив

Кругов раньше не было.

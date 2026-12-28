# Вердикт гейта review — окно `037` / фича `039` «латентность `POST /capture/load` — синхронная вставка `fast_executemany`»

> Канон — `standarts/templates/gate-verdict-template.md`; при расхождении главнее канон.

## Круг 1 — АКТУАЛЬНЫЙ ВЕРДИКТ

verdict: **PASS** (с рекомендациями: must-fix нет, should-fix 3, nit 5 — одной пачкой в `docs/backlog.md`)
commit: `2859344` (код-SHA; прогон — на рабочем дереве `21ac530` = `2859344` + docs-only: заморозка,
`docs/pitfalls.md`, `docs/deployment-profile.md`, `AGENTS.md`, `specs/039/tasks.md`, вердикт verify)
base: `c033e7f`
предыдущий круг: нет — круг 1
gate: `скилл speckit-review (Hermes) → делегат code-reviewer · маршрут review (custom:aigw · glm-5.4@Finotdel2_GLM · reasoning high)`
run: `2026-12-28`, область — инкремент `c033e7f..af91030` (код + docs-доставщики П.6/FR-004 из
заморозки — по V-3 вердикта verify; диф `037-r1-review.patch`, sha256 `02f05d4f7c3a…`, read-only;
после возврата делегата — та же сумма, дерево чистое)
вне предмета: `41a121c`, `69fc1ff`, `4c53836`, `9689731` — docs до старта окна; `.specify/feature.json`
suite: `1144 passed / 0 failed / 0 errors / 0 skipped` — команда гейта verify (тот же код-SHA;
`11 deselected` = slow, прогнаны отдельно: 11/11 на обоих положениях); очно в гейте review —
`pytest -q tests/test_capture_load_writer_path.py tests/unit/test_capture_insert_sizes.py
tests/test_capture_load.py` → 92 passed на каждом положении (без переменной — 22), ResourceWarning нет;
линт и типы — `ruff check src tests scripts` чист

### Ограничения утверждения

- Слой `pyodbc` (живой `fast_executemany`, `setinputsizes` на курсоре ODBC, `QueuePool(1/1)`,
  гонка под `UNIQUE` на MS SQL, URL с Driver 18) автотестами не исполняется — доказательство первая
  живая публикация (В-1); откат — `CAPTURE_LOAD_WRITER=insertmanyvalues`.
- `skip`: 0; `11 deselected` — маркер `slow`.
- Скрипт замера прогнан против локального HTTP-сервера (201 → 0, 500 → 1 + тело, таймаут → 1,
  без токена → 2), не против боевого контура.
- Маршрут `fast_executemany` подтверждён зондами по исходникам SQLAlchemy 2.0.36, не прогоном на MS SQL.

## must_fix

пусто

## deferred

Все — `docs/backlog.md`, раздел «Латентность публикации захвата (039 / F21)»:

- **S-1 (should_fix)** `src/app/capture/writer.py:244-250` — `IntegrityError` вне гонки
  (`winner is None`) логирует `exc.orig` и делает `raise` внутри своей ветки, минуя предупреждение
  «Отказ публикации: путь=…»; FR-008 требует имя пути. Фикс — добавить `writer_path` в тот warning.
- **S-2 (should_fix)** `tests/conftest.py:174-177` — тест эквивалентности строит sync-движок мимо
  `get_capture_engine()`: переключатель на реальном маршруте не проводится, sqlite-ветка движка
  без теста.
- **S-3 (should_fix)** `tests/unit/test_capture_insert_sizes.py:33,44` — тест собирает INSERT без
  `capture_id` (28 параметров), реальный — 29; юнит-тест реальной формы строки. Документы
  (research R-1/R-3, data-model, contracts §4) поправлены тем же docs-коммитом.
- **N-1 (nit)** `src/db/session.py:152` — docstring про «блокировки»: `close()` делает rollback пула;
  на путях раннего возврата — на цикле событий. Явный `session.rollback()` в `writer.py:195/:257`.
- **N-2 (nit)** `src/db/session.py:121-122` — двойной `get_settings()`.
- **N-3 (nit)** `tests/conftest.py` — дублирование `_coerce_sync_url`.
- **N-4 (nit)** `tests/test_capture_load_writer_path.py` `_fresh_registry` — лишний `reset_engine()`.
- **N-5 (nit)** `scripts/measure-capture-load.py` — `FileNotFoundError`/`httpx.InvalidURL` дают
  traceback вместо кодов 0/1/2; `--timeout` без валидации.
- Из вердикта verify: V-1 (пустой `test_loop_is_not_blocked`), V-2 (FR-008 без автотеста), V-4
  (неточный комментарий юнит-теста; уточнение review: на движке маркеры именованные `:param`,
  не `qmark`), `scripts/measure-spec-split.py` — 5 замечаний ruff до инкремента.
- Для планирующего чата (не код): `CAPTURE_LOAD_WRITER` не рендерится в `.env` — откат на бою
  недоступен до строки в `render_env` (строка в бэклоге от 28.12, предпосылка деплоя F21).

## Правки после `PASS`

пусто (docs-поправка «28 → 29 параметров» в `specs/039/*` — документы, кода не касается:
самотест `1144/1144` неизменен, команда гейта verify).

## Критерии приёмки из спеки

| Критерий | Итог | Чем подтверждён |
|---|---|---|
| Конституция III: одна транзакция, откат на любом исключении, идемпотентность до разбора, аудит | PASS | чтение `writer.py:168-280` + 92 passed на обоих положениях; ResourceWarning нет |
| Слушатель размеров: условия, порядок, типы, чужие выражения | PASS | зонды SA 2.0.36: `executemany=True`, `isinsert=True`, `AnnotatedTable` по `==`; `compiled.params == positiontup == маркеры` 29/29; `DateTime` вне `Date` → `TypeError` |
| Положение отката = прежний механизм | PASS | `use_insertmanyvalues=True` на sync-движке без флага — те же страницы, что на async-пути |
| Границы брифа: planning/, declared_inputs/, миграции, CI, web, consumer-guide, зависимости | PASS | диф по путям пуст; `pyproject`/`requirements` не тронуты; патчей SQLAlchemy/aioodbc нет |
| Секреты | PASS | токен и URL БД не печатаются (скрипт против локального сервера; warning пути без URL) |
| Скрипт замера: multipart, Bearer, коды выхода | PASS | локальный HTTP-сервер: 201→0, 500→1+тело, таймаут→1, без токена→2 |
| Стиль, ruff, процессный набор | PASS | ruff чист; процессный набор 34 985 символов (< 50k) |

Полный отчёт: `_scratch/gates/037/037-review-report.md` (станция).

## Архив

Кругов раньше не было.

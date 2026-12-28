# Заморозка и передача — окно `037` (F21, фича `039`)

Бриф: [docs/task-specs/037-capture-load-latency.task-spec.md](../task-specs/037-capture-load-latency.task-spec.md).
Спека и план: [specs/039-capture-load-fast-executemany/](../../specs/039-capture-load-fast-executemany/spec.md).

```text
БАЗА: c033e7f (родитель коммита брифа 9689731 — проверена первым действием; предок кода
      2e578f4 в истории: merge-base --is-ancestor истинно; src/ и tests/ с 2e578f4 не менялись,
      базовое число 1122/0/11 взято из docs/handoff/038-freeze.md без повтора прогона)
ФАЗА: реализация, завершена; гейты круга 1 — парный PASS на код-SHA 2859344
      (docs/gates/037-verify.md, docs/gates/037-review.md); остаток находок — одной пачкой
      в docs/backlog.md, раздел «Латентность публикации захвата (039 / F21)»
SHA: 2859344 (последний КОД-коммит; диапазон инкремента гейтов — c033e7f..2859344)
ТЕСТЫ (Linux-станция Hermes, дерево кода = 2859344; префикс LD_LIBRARY_PATH — см. ГРАБЛИ 3):
  LD_LIBRARY_PATH=/opt/data/workspace/_env/finplan-odbc/lib env -u PYTHONPATH .venv/bin/python
    -m pytest -q -> 1144 passed / 0 failed / 0 skipped / 11 deselected (1193.01s = 19:53;
    PID 410930, лог _scratch/037_pytest_full.log)
  SKIP: 0 skipped; 11 deselected — тесты с маркером slow (addopts "-m 'not slow'",
  pyproject) — постоянное правило проекта (то же число в заморозках 033 и 038)
  … -m pytest -q -m slow, CAPTURE_LOAD_WRITER=fast_executemany -> 11 passed / 0 failed (98.17s)
  … -m pytest -q -m slow, CAPTURE_LOAD_WRITER=insertmanyvalues -> 11 passed / 0 failed (106.16s)
  (лог _scratch/037_pytest_slow.log; замеры «полный приём через эндпоинт (SQLite)»:
  150 000 строк — 9,54 с / 10,20 с; на MS SQL показатель иной — см. НЕ ПОКРЫТО)
  env -u PYTHONPATH .venv/bin/python -m ruff check src tests -> All checks passed!
  (scripts/measure-capture-load.py — ruff чист отдельно; каталог scripts/ в CI не линтится)
  cd web && npm test -> не запускался: фронт не тронут (git diff по web/ пуст); число 191 —
  по ссылке на заморозку 038
СОСТАВ ЧИСЛА: pytest 1144 = 1122 (база, docs/handoff/038-freeze.md) + 22 новых:
  9 — tests/unit/test_capture_insert_sizes.py (размеры параметров по типам, слушатель с
  фиктивным курсором), 13 — tests/test_capture_load_writer_path.py (маршрутизация движка,
  отказ старта, _coerce_sync_url, эквивалентность двух положений, строка журнала, гонка,
  неблокировка цикла). Прежние тесты без изменения числа: tests/test_capture_load.py —
  ожидания не правились (git diff по файлу пуст), golden tests/golden/ не изменились.
  slow 11 = 11 (база), файлы не менялись.
СОСТАВ КОММИТА (инкремент c033e7f..2859344; код — два последних):
  9689731, 4c53836, 69fc1ff, 41a121c — docs до старта окна (бриф, §6, В-1, записка ротации)
  24c984f docs(039) — спека, чек-лист, backlog (render_env)
  9ad4219 docs(039) — plan, research, contracts, data-model, quickstart
  143f244 docs(039) — tasks.md
  f609373 feat(capture) — src/app/capture/{writer,insert_sizes}.py, src/app/config.py,
    src/app/routers/capture.py, src/db/session.py, tests/conftest.py,
    tests/test_capture_load_writer_path.py, tests/unit/test_capture_insert_sizes.py
  2859344 feat(capture) — scripts/measure-capture-load.py, src/app/capture/writer.py
СДЕЛАНО: по предметам П.1–П.6 брифа (REQ-1…REQ-9).
  П.1 — publish_capture и его хелперы — sync над sqlalchemy.orm.Session, роутер зовёт через
  run_in_threadpool; одна транзакция, один коммит, async-сессия не держится. Движок
  mssql+pyodbc, fast_executemany=True -> порция CHUNK_ROWS одним executemany (проверено по
  исходникам 2.0.36, research R-2). Пул pool_size=1, max_overflow=1, pool_pre_ping (A-3).
  П.2 — Settings.capture_load_writer: Literal["fast_executemany","insertmanyvalues"] =
  "fast_executemany"; переменная CAPTURE_LOAD_WRITER; иное значение — ValidationError при
  get_settings() (отказ старта, имя поля в ошибке); прежний путь — положение отката на том же
  движке. deployment-profile.md дополнен.
  П.3 — прежние тесты load-пути зелёны на обоих положениях (1144 и slow 11/11);
  test_same_file_both_paths_same_data — строки, заголовок версии и тело 201 совпадают
  (кроме capture_id, loaded_at).
  П.4 — INFO строка writer.py: путь, grain, строк, длительность (вход -> коммит); отказ пути
  (не 422) — warning с путём и классом исключения, 500 без подмены механизма (В7).
  П.5 — scripts/measure-capture-load.py: httpx, токен из окружения (CAPTURE_LOAD_TOKEN),
  elapsed, вне pytest и CI.
  П.6 — docs/pitfalls.md: действующее состояние + ловушка размеров параметров; указатель
  AGENTS.md дополнен одной строкой.
  Сверх брифа внутри предметов: REQ-5 — слушатель с фиктивным курсором; гонка публикаций
  получила юнит-тест (ранее не была покрыта); BigInteger -> SQL_BIGINT в таблице размеров.
НЕ СДЕЛАНО: живая публикация, MR и деплой — владелец (В-1). «balances ≤ 2 мин» — не измерено:
копии БД нет, критерий — замер после деплоя (скрипт + журнал + протокол соседей).
НЕ ПОКРЫТО НА SQLITE: слой pyodbc (fast_executemany, setinputsizes на живом курсоре, пул
  QueuePool) автотестами не исполняется — SQLite не воспроизводит MS SQL; на SQLite оба
  положения делают одинаковые INSERT-страницы, слушатель — no-op. Доказательство — первая
  живая публикация; откат — CAPTURE_LOAD_WRITER=insertmanyvalues + рестарт. Гонка публикаций
  на MS SQL (UNIQUE под двумя соединениями) — тоже только живьём.
ОТЛОЖЕНО (docs/backlog.md): .gitlab-ci.yml render_env — CAPTURE_LOAD_WRITER не дойдёт до
  боевого контейнера без строки в CI; решить до деплоя, иначе откат переключателем на бою
  недоступен (CI окно не трогало — ограничение брифа).
ОТКРЫТО: must-fix нет. Остаток после парного PASS (не правится, одной пачкой в docs/backlog.md):
  review should-fix 3 (S-1…S-3), nit 5 (N-1…N-5); verify deferred V-1, V-2, V-4.
  Расхождение, исправленное в документах тем же docs-коммитом (review S-3): research/data-model/
  contracts говорили «28 параметров, capture_id — IDENTITY», код передаёт capture_id явно —
  параметров 29 (SQL_BIGINT в таблице размеров уже был). Для планирующего чата: (1) бриф считал
  ~72 строки на страницу insertmanyvalues — верно (29 параметров); (2) REQ-4 ссылался на «те же
  файлы тестов», но теста гонки не было — добавлен; (3) «отказ старта» на неверном значении —
  в lifespan (uvicorn), `import app.main` с `bogus` проходит.
ДАЛЬШЕ: цикл гейтов speckit-gate-loop завершён парным PASS круга 1 на c033e7f..2859344
  (поверх — только docs-only). Дальше — владелец: MR, деплой, первая живая публикация
  (в журнале `путь=fast_executemany`; паспорт = заголовок = агрегат строк); откат
  переключателем на бою — только после строки CAPTURE_LOAD_WRITER в render_env (бэклог);
  замер на трёх зернах — планирующий чат (quickstart.md), «balances ≤ 2 мин» — цель.
ГРАБЛИ:
  1. Сравнение таблицы в слушателе — по ==, не is: ORM insert(CaptureRow) несёт
     AnnotatedTable, тождественный оригиналу, но не тот же объект.
  2. На станции pyodbc импортируется только с LD_LIBRARY_PATH=_env/finplan-odbc/lib
     (нет libodbc.so.2 в системе); db.session поэтому тянет insert_sizes лениво, иначе
     набор падает на импорте. В CI образ имеет unixODBC — без префикса.
  3. Тестовая БД — in-memory SQLite с shared cache и уникальным именем на движок: два
     движка (async читает, sync пишет в рабочем потоке) видят одну базу; plain
     «sqlite+aiosqlite://» для этой пары не работает.
```

# Research — Латентность `POST /capture/load` (039, окно 037 / F21)

**Дата**: 2026-12-28 · **Спека**: [spec.md](spec.md) · **База кода**: `2e578f4` (HEAD на старте
`41a121c`, поверх — только docs).

## Каталог сервисов (Phase 0, обязательная проверка)

Ускоряемая возможность — внутренний механизм записи этого сервиса; готового сервиса или
общего механизма массовой вставки в организации нет (`../bi-catalog` — чтение, не запись;
ФинПлан — потребитель, читает read-only). Service Catalog MCP на станции не настроен —
выполнен ручной поиск по репозиториям станции; в MR зафиксировать эту строку.

## Разведка кода (explorer `fast`, 28.12, HEAD `41a121c`)

Карта брифа (23.12, `235119f`) сверена — `git diff --stat 235119f..HEAD` по разведанным файлам
пуст, адреса совпадают. Ключевое, чего в брифе нет:

- `publish_capture` сегодня — **async** над `AsyncSession` (`writer.py:160-167`), роутер зовёт её
  чистым `await` в цикле событий (`capture.py:210`); `run_in_threadpool`/`to_thread` в `src/` нет
  ни разу. Чтение файлового объекта `rows` (уже на диске) идёт в цикле событий — блокировка
  существует и сегодня, потоко-безопасность только улучшится.
- В `Settings` нет ни одного `Literal`-поля и валидатора — переключатель с отказом старта будет
  первым (`config.py:6-63`); теста на `ValidationError` в `tests/` нет.
- INFO-строки публикации уже две: `writer.py:249-256` (создана) и `capture.py:236-243` (роутер,
  обе исхода). Формат — lazy `%`, extra-полей нет.
- Тесты: `tests/conftest.py:85-103` — async in-memory SQLite `StaticPool`; клиент —
  `app.dependency_overrides[get_session]` (`:136-150`); `caplog` в `test_capture_load.py` не
  используется. Golden — не SQL-эталоны, а чистая функция `build_capture_payload`
  (`tests/unit/test_capture_payload.py`) → от механизма вставки не зависят.
- Гонка публикаций (`writer.py:226-244`) автотестом не покрыта вовсе.
- `.gitlab-ci.yml:156-176` (`render_env`) рендерит `.env` из явного списка переменных —
  `CAPTURE_LOAD_WRITER` не дойдёт до контейнера без строки в CI (вне окна, бэклог).
- `pyodbc==5.2.0` уже зависимость (sync-драйвер alembic); `httpx==0.27.2` — в requirements и в
  `.venv`; `requests` нет.

## R-1. Где живёт синхронное ядро — оба положения на одном ядре

**Решение.** `publish_capture` становится синхронной функцией над синхронной `Session`
(В2 брифа). Переключатель выбирает только механизм вставки строк: флаг движка
`fast_executemany` (только `mssql+pyodbc`) и событие курсора размеров параметров. Положение
`insertmanyvalues` идёт через то же ядро — SQLAlchemy 2.0 по умолчанию собирает страницу
`INSERT … VALUES (…),(…)` с `floor(2099/29)=72` строки (29 параметров, включая `capture_id` —
он передаётся явно, как и строки; поправка review S-3: сначала здесь стояло 28; `MSDialect.insertmanyvalues_max_parameters
= 2099`, `insertmanyvalues_page_size = 1000`; `sqlalchemy/dialects/mssql/base.py:3024-3039`),
то есть тот же стейтмент-паттерн, что сегодня.

**Обоснование.** Дублировать публикацию (идемпотентность, заголовок, сверка, UPDATE, гонку) в
async- и sync-вариантах — две логики с общим контрактом и единственным guards — сравнительный
тест; откат переключателем означал бы откат к другой кодовой ветке, а не к другому механизму.

**Альтернативы.** (а) держать async-путь как положение отката и sync-путь рядом — отклонено выше;
(б) `asyncio.to_thread` вместо `run_in_threadpool` — to_thread не уважает лимитер anyio,
`run_in_threadpool` — штатный механизм Starlette, оба неблокирующи; выбран второй.

## R-2. Маршрут `fast_executemany=True` в SQLAlchemy 2.0.36 — проверено по исходникам

```
sqlalchemy/dialects/mssql/pyodbc.py:662-664
    self.fast_executemany = fast_executemany
    if fast_executemany:
        self.use_insertmanyvalues_wo_returning = False
sqlalchemy/dialects/mssql/pyodbc.py:721-723 (do_executemany)
    if self.fast_executemany: cursor.fast_executemany = True
sqlalchemy/engine/default.py:1406-1416
    if self.isinsert and compiled._insertmanyvalues: EXECUTEMANY → INSERTMANYVALUES
    else: EXECUTEMANY
sqlalchemy/engine/base.py:1615-1617
    keys = sorted(distilled_parameters[0])   # порядок колонок в VALUES
docs pyodbc.py:306-312: «versionchanged 2.0.9 — fast_executemany … takes effect for all
    INSERT statements executed with multiple parameter sets, which don't include RETURNING»
```

**Вывод.** На sync-двигателе `mssql+pyodbc` с `fast_executemany=True` вызов
`session.execute(insert(CaptureRow), chunk)` уходит ОДНИМ `cursor.executemany` с
`fast_executemany=True` — без RETURNING, `insertmanyvalues` выключен флагом. На положении
`insertmanyvalues` тот же вызов уходит страницами. Код вставки в ядре — один и тот же.

**Риск.** Проверка — по исходникам и документации, не прогоном: MS SQL на станции нет (В-1).
`capture_id` передаётся в каждой строке явно (не IDENTITY в INSERT — поправка review S-3),
RETURNING не нужен → `insertmanyvalues` для этой вставки не применяется.

## R-3. Размеры параметров — событие курсора, SQLAlchemy их не ставит

**Решение.** `before_cursor_execute` на синхронном движке (только положение `fast_executemany`):
если `executemany` и выражение — INSERT в `capture_row`, вызвать
`cursor.setinputsizes(sizes)`; размеры — по типам колонок из `CaptureRow.__table__.c` в порядке
имён байндов скомпилированного выражения (`compiled.params.keys()`; порядок — `sorted(ключей
первого dict)`, `engine/base.py:1616`). Курсоры без `setinputsizes` (SQLite) пропускаются.

**Обоснование.** `sqlalchemy/dialects/mssql/pyodbc.py:324-330`: «`cursor.setinputsizes()` is used
for all statement executions, except for `cursor.executemany()` calls when fast_executemany=True».
То есть на нужном нам пути SQLAlchemy размеры НЕ ставит, а pyodbc без них выводит размер
строкового/бинарного параметра из первой строки массива — `NULL` даёт «String data, right
truncation» на следующих (В4). Патчить внутренности SQLAlchemy и обёртку курсора запрещено (В2).

**Таблица типов** (диалектная реализация типа, не «сырый» тип колонки: `_ref_type()` —
`LargeBinary(16).with_variant(mssql.BINARY(16), "mssql")`, `models.py:103-109`):

| Тип колонки (mssql-имплементация) | Размер `setinputsizes` | Колонки |
|---|---|---|
| `NVARCHAR(n)` (`String` с длиной) | `(SQL_WVARCHAR, n, 0)` | grain 10, channel 30, analytic_group_code 5, analytic_group_name 150, source_code 20, wh_type 30, wh_type_rest 30, dept_group 30, request_name 200, plan_name 200, cw_name 200, plan_type_name 150 |
| `DECIMAL(p,s)` (`Numeric`) | `(SQL_DECIMAL, p, s)` | qty_pcs (18,3), mass_g (18,3), mass_fine_g (18,3), cost_rub (18,2) |
| `BINARY(16)` (`_Binary`) | `(SQL_BINARY, 16, 0)` | series_ref, warehouse_ref, warehouse_rest_ref, contractor_ref, request_ref, plan_ref, cw_ref, nomenclature_ref |
| `DATE` | `SQL_TYPE_DATE` | period |
| `BIT` (`Boolean`) | `SQL_BIT` | contract_type_d, use_flag |
| `INT` (`Integer`) | `SQL_INTEGER` | row_no |

Итого 29 параметров — все колонки, включая `capture_id` (`BIGINT` → `SQL_BIGINT`; передаётся явно —
поправка review S-3: в первом варианте здесь было «28, минус IDENTITY», что код опроверг).
Длины строк в ридере уже
проверяются в приложении (`csv_reader.py:18`), поэтому размер по колонке не режет корректные
данные. Проверка порядка и состава — юнит-тестом с фиктивным курсором (A-5).

**Альтернативы.** `DialectEvents.do_setinputsizes` — SQLAlchemy зовёт его только когда сама
ставит размеры, а на этом пути не ставит; хардкод списка длин — запрещён брифом (В4).

## R-4. Пул синхронного движка

**Решение.** `QueuePool(pool_size=1, max_overflow=1, pool_pre_ping=True)` для MS SQL; для SQLite в
тестах — `StaticPool` + `check_same_thread=False` (по образцу `get_engine`, `session.py:46-63`).
Кэш движка — модульный, сброс в `reset_engine()`.

**Обоснование.** Бриф: «пул по числу одновременных публикаций (одна)» → `pool_size=1`;
`max_overflow=1` — иначе вторая одновременная публикация того же ключа ждала бы соединение до
таймаута пула (30 с → 500) вместо контрактного разрешения гонки через UNIQUE (200/409).
Overflow-соединение закрывается после возврата — устойчивый размер пула 1. Пул async-движка
не растёт: роутер больше не открывает async-сессию для публикации.

## R-5. Переключатель в `Settings`

**Решение.** `capture_load_writer: Literal["fast_executemany", "insertmanyvalues"] =
"fast_executemany"` (В5, В6). Неверное значение — `pydantic.ValidationError` при первом
`get_settings()` — отказ старта, в тексте ошибки имя `capture_load_writer`. Переменная окружения —
`CAPTURE_LOAD_WRITER` (префикса нет, `model_config` без `env_prefix`, `config.py:7-9`).
Движок строится по значению при первом обращении (кэш) — смена требует рестарта, как и заявлено
в брифе. Имя документируется в `docs/deployment-profile.md` рядом с остальными переменными.

**Обоснование.** `Literal` — штатный механизм pydantic: отказ без единой строки своего кода и
с именем поля в ошибке; валидатор с `raise` потребовал бы своего теста на текст. Значение
читается ещё и в строке журнала (R-6).

## R-6. Строка журнала публикации

**Решение.** Расширить существующую INFO-строку `writer.py:249` (созданная публикация):
`…, путь=%s, длительность=%.3f с` — путь (`capture_load_writer`), `grain`, число строк уже есть.
Длительность — `perf_counter()` от входа в `publish_capture` до коммита (A-6). Строка роутера
`capture.py:236` не меняется. Отказ нового пути: 500 без подмены механизма (В7) — имя пути уже
есть в строке журнала успешной публикации; при отказе пишется `log.warning` с путём и классом
исключения, детали БД — как сегодня, в лог, не в ответ.

**Обоснование.** Одна строка — один источник замера (В8); существующий формат lazy `%` без
extra — сохранён, `caplog`-тест сравнивает `record.getMessage()`.

## R-7. Тестовая среда — одна БД на два движка

**Решение.** In-memory SQLite с shared cache: async-движок
`sqlite+aiosqlite:///file:<имя>?mode=memory&cache=shared&uri=true` (`StaticPool`), sync-движок
для публикации — `sqlite:///file:<имя>?…` (`StaticPool`, `check_same_thread=False`,
`PRAGMA foreign_keys=ON`). `<имя>` уникально на движок. Зонд 28.12 (`_scratch/037_probe_f21.py`):
запись через sync-сессию в `asyncio.to_thread` видна async-сессии, откат оставляет ничего,
обратное чтение — тоже. `planning_client`/клиентские фикстуры перекрывают `get_capture_session`
(новая dependency) синхронной `sessionmaker` на том же `<имя>`.

**Обоснование.** `test_capture_load.py` читает строки обратно через async-`planning_sessionmaker`:
publication обязана писать в ту же БД. Файловая временная БД — запасной вариант, если
shared cache даст «database table is locked» в остальном наборе (там один async-движок, гонок
нет — ожидается зелёным).

**Ограничение.** На SQLite оба положения исполняют одинаковые INSERT-страницы: флаг
`fast_executemany` к диалекту SQLite не применяется, `setinputsizes` у курсора нет. Слой
`pyodbc` автотестами не покрыт (A-5) — доказательство на бою.

## R-8. Скрипт замера

**Решение.** `scripts/measure-capture-load.py`: `httpx` (уже зависимость), аргументы `--url`,
`--meta`, `--rows`, токен из переменной окружения (имя — `--token-env`, по умолчанию
`CAPTURE_LOAD_TOKEN`), таймаут 900 с как у соседей. Печатает код ответа, elapsed, `capture_id`,
`created`, `row_count`. Docstring с запуском. Секрета в коде и выводе нет. Запуск на бою —
только владелец.

**Обоснование.** Скрипт — HTTP-клиент, он намеряет то, что видит сосед (ответ целиком, с лагом
~20 с), а журнал сервиса — вставку до коммита. Разница чисел — вклад лага.

## Открытых `NEEDS CLARIFICATION` нет

Все решения — по брифу (В1–В8, Р-1…Р-8) и исходникам; отклонения и расхождения — в
[spec.md](spec.md), Clarifications; CI-строка — в `docs/backlog.md`.

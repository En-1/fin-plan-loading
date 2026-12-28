# Контракт: путь записи публикации захвата (внутренний, 039)

**Дата**: 2026-12-28 · **Спека**: [spec.md](spec.md) · **Исследования**: [research.md](../research.md)

HTTP-контракт публикации **не меняется** — действует
[`specs/008-registr-zahvata-vyborki/contracts/capture-load-endpoint.md`](../../008-registr-zahvata-vyborki/contracts/capture-load-endpoint.md):
коды 201/200/409/422, тела, «идемпотентность до разбора тела», гонка публикаций. Ниже — только
внутренние контракты, которые проверяют тесты и гейты.

## 1. Настройка (`src/app/config.py`)

```
capture_load_writer: Literal["fast_executemany", "insertmanyvalues"] = "fast_executemany"
```

| Условие | Результат |
|---|---|
| `CAPTURE_LOAD_WRITER` не задана | `fast_executemany` |
| `CAPTURE_LOAD_WRITER=insertmanyvalues` | прежний механизм вставки (страницы `insertmanyvalues`) |
| любое иное значение | `pydantic.ValidationError` при `get_settings()`; в тексте — `capture_load_writer`; сервис не стартует |

## 2. Движок и сессия (`src/db/session.py`)

```
get_capture_engine() -> Engine          # кэш на процесс; reset_engine() сбрасывает и его
get_capture_session() -> AsyncIterator[Session]   # FastAPI Depends; async-генератор,
                                                   # sync Session закрывается в finally
```

Правила построения движка по `database_url` и `capture_load_writer`:

| URL | `fast_executemany` | `insertmanyvalues` |
|---|---|---|
| `mssql+pyodbc` (после приведения) | `create_engine(url, fast_executemany=True, pool_pre_ping=True, pool_size=1, max_overflow=1)` + слушатель размеров | `create_engine(url, pool_pre_ping=True, pool_size=1, max_overflow=1)` |
| `sqlite` (тесты) | `create_engine(url, StaticPool, check_same_thread=False)` + слушатель (no-op) | то же без слушателя |

Параметры пула и `pool_pre_ping` к SQLite не применяются (по образцу `get_engine`,
`session.py:51-61`).

## 3. Синхронное ядро (`src/app/capture/writer.py`)

```
def publish_capture(session: Session, meta: CaptureMeta, rows_stream: IO[bytes], *,
                    loaded_by: str, chunk_size: int = CHUNK_ROWS) -> CaptureAccepted
async def find_capture_version(...)  →  def find_capture_version(session: Session, ...)
async def load_known_group_codes(...) → def load_known_group_codes(session: Session)
```

- Порядок операций и исключения (`CaptureConflictError`, `CaptureRejectedError`, `IntegrityError`
  → гонка) — прежние (`writer.py:180-247`); меняется только `await` → sync и `AsyncSession` →
  `Session`. `build_capture_payload` и golden не трогаются.
- Вставка порции — `session.execute(insert(CaptureRow), rows)` без изменений; механизм задаёт движок.
- Строка журнала (INFO, `fin_plan.capture.writer`), только `created=True`:
  `Опубликована версия захвата {capture_id}: as_of={as_of}, grain={grain}, строк={n},
  неизвестных групп={k}, путь={capture_load_writer}, длительность={s:.3f} с`.
- Отказ (любое исключение): `rollback`, `raise`; `log.warning` с путём и классом исключения;
  ответ 500; автоматической подмены механизма нет (FR-008).

## 4. Размеры параметров (`src/app/capture/insert_sizes.py`)

```
capture_param_sizes(compiled: Compiled, dialect: Dialect) -> list[tuple]
    # порядок — compiled.params.keys(); тип — байнд.bind.type.dialect_impl(dialect)
before_cursor_execute(conn, cursor, statement, parameters, context, executemany)
    # если executemany и context.isinsert и context.compiled.statement.table == CaptureRow.__table__
    # и hasattr(cursor, "setinputsizes"): cursor.setinputsizes(capture_param_sizes(...))
```

Таблица типов — [research.md R-3](../research.md). Требования:

- длины, точность и масштаб берутся из типа колонки, не из значений первой строки;
- для `capture_row` список содержит 29 элементов — по числу параметров выражения (все колонки,
  `capture_id` передаётся явно → `SQL_BIGINT`; поправка review S-3 к «28»);
- на курсоре без `setinputsizes` — no-op; на выражениях не-`capture_row` — no-op.

## 5. Роутер (`src/app/routers/capture.py`)

```
session: Session = Depends(get_capture_session)       # вместо AsyncSession/Depends(get_session)
result = await run_in_threadpool(publish_capture, session, document, stream,
                                 loaded_by=_loaded_by(user))
```

Остальное (разбор формы, 422/409/200, `_accepted_to_jsonable`, строка журнала роутера) — без
изменений.

## 6. Скрипт замера (`scripts/measure-capture-load.py`)

```
env -u PYTHONPATH .venv/bin/python scripts/measure-capture-load.py \
    --url https://<контур>/api/v1/fin-plan/capture/load --meta meta.json --rows rows.csv.gz \
    [--token-env CAPTURE_LOAD_TOKEN] [--timeout 900]
```

Вывод: код ответа, elapsed (с, три знака), `capture_id`, `created`, `row_count`; при 4xx/5xx — тело
ответа. Токен — только из переменной окружения, в вывод не попадает. Multipart: `meta` — файл,
`rows` — файл (имя файла передаётся). В pytest и CI не входит.

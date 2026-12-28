# Data model — 039 (окно 037 / F21)

**Дата**: 2026-12-28 · **Спека**: [spec.md](spec.md)

## Схема БД — без изменений (Р-4, FR-009)

Миграций нет. Таблицы `capture_batch`, `capture_row` — как есть: CHECK, составной FK, индексы,
PAGE-сжатие. Ни одна колонка, констрейнт или индекс не меняется; golden
`tests/golden/capture_write_payload_*` — эталоны чистой функции `build_capture_payload`, от
механизма вставки не зависят и не меняются.

Что читает новый слой из метаданных (только чтение, для `setinputsizes`): `CaptureRow.__table__.c`
— тип каждой колонки (диалектная реализация под mssql) и `nullable`. Состав 29 колонок —
`src/db/models.py:690-825`; в INSERT уходят 28 (`capture_id` — IDENTITY).

## Сущности вне БД

### Настройка `capture_load_writer`

| Поле | Тип | Значения | Default | Окружение |
|---|---|---|---|---|
| `capture_load_writer` | `Literal["fast_executemany", "insertmanyvalues"]` | механизм вставки строк публикации | `fast_executemany` | `CAPTURE_LOAD_WRITER` |

Правила: иное значение — `ValidationError` при первом `get_settings()` → отказ старта с именем
поля. Читается при первом обращении к движку (кэш) и при формировании строки журнала публикации;
смена значения требует рестарта.

### Синхронный движок публикации (кэш процесса)

Атрибуты: `database_url` (приводится к sync-схеме: `mssql+aioodbc → mssql+pyodbc`,
`sqlite+aiosqlite → sqlite`), положение переключателя, флаг `fast_executemany` (только
`mssql+pyodbc`), слушатель `before_cursor_execute` (только `fast_executemany`), пул
(`pool_size=1, max_overflow=1, pool_pre_ping=True`; SQLite — `StaticPool`).

Состояния: не построен → построен (кэш) → сброшен (`reset_engine()`). Переход «построен →
другое положение» невозможен без сброса — поэтому откат требует рестарта.

### Строка журнала публикации (событие, не таблица)

Поля: `capture_id`, `as_of`, `grain`, `row_count`, `unknown_count`, **`путь`**
(`capture_load_writer`), **`длительность, с`** (вход в `publish_capture` → коммит). Уровень INFO,
логгер `fin_plan.capture.writer`. Пишется только на созданную публикацию.

## Целостность и состояния

- Публикация: `начата → (заголовок flush → строки порциями → сверка → UPDATE) → commit` |
  `→ rollback` (любой отказ). Промежуточных видимых состояний нет — одна транзакция.
- Гонка: `IntegrityError` на UNIQUE `(as_of, grain)` → `rollback` → повторный поиск победителя →
  `200` (тот же отпечаток и характеристики) | `409` (иное) | `raise` (победителя нет — не гонка).
- Объём: порция `CHUNK_ROWS = 5_000` строк в памяти; набор целиком в память не собирается.

# Phase 1 Data Model: мера «масса в чистоте» в регистре захвата

Изменения — только добавление колонок и полей; ни одна существующая колонка/поле не меняет тип,
nullable-статус или смысл. Источник решений — [ADR-0006](../../docs/adr/0006-mass-fine-v-registre-zahvata.md)
и [research.md](research.md).

## Схема БД (миграция `0010_capture_mass_fine`, Revises: `0009_capture_hygiene`)

| Таблица | Колонка | Тип | Nullable | Комментарий |
|---|---|---|---|---|
| `capture_row` | `mass_fine_g` | `NUMERIC(18,3)` | да | симметрично `mass_g` той же таблицы (тот же тип, scale 3) |
| `capture_batch` | `checksum_mass_fine_g` | `NUMERIC(28,3)` | да | симметрично `checksum_qty_pcs`/`checksum_mass_g` |
| `capture_purge_item` | `checksum_mass_fine_g` | `NUMERIC(28,3)` | да | снимок характеристики версии на момент удаления; построчной меры здесь нет и не будет (ADR-0006, поправка 1) |

`nullable=True` — обязательное свойство (не выбор реализации): существующие 185 091 строка и версии
`capture_id` 35/36 приняты до контракта, несущего эту меру, и обязаны остаться читаемыми как
«неизвестно», а не как «ноль» (ADR-0006, «Семантика NULL»).

Бэкфилла нет ни для одной из трёх колонок.

## Доменные типы (`src/app/capture/models.py`)

| Тип | Поле | Было | Стало |
|---|---|---|---|
| `CaptureMeta` | `checksum_mass_fine_g` | — | `Decimal \| None` (новое поле, из `meta.checksums.mass_fine_g`, необязательный ключ) |
| `CaptureAccepted` | `checksum_mass_fine_g` | — | `Decimal \| None` (новое поле, эхо принятого/существующего значения) |
| `CaptureVersionSnapshot` | `checksum_mass_fine_g` | — | `Decimal \| None` (новое поле; читается там же, где `checksum_qty_pcs`/`checksum_mass_g`, в двух местах `retention.py`) |
| `PurgeCandidate` | — | без изменений | значение доступно через `.version.checksum_mass_fine_g` |

## Разбор потока (`src/app/capture/csv_reader.py`)

| Имя | Было | Стало |
|---|---|---|
| `COLUMNS_SUMMARY` | 9 колонок | без изменений — легаси-вариант (см. `COLUMNS_SUMMARY_LEGACY` ниже) |
| `COLUMNS_SUMMARY_EXTENDED` (новое) | — | `COLUMNS_SUMMARY + ("mass_fine_g",)` — 10 колонок |
| `COLUMNS_DETAIL` | `COLUMNS_SUMMARY + COLUMNS_DETAIL_EXTRA` | легаси-вариант, 17 колонок (без изменений) |
| `COLUMNS_DETAIL_EXTENDED` (новое) | — | `COLUMNS_SUMMARY_EXTENDED + COLUMNS_DETAIL_EXTRA` — 18 колонок |
| `HEADER_VARIANTS_BY_GRAIN` (новое) | — | `{grain: (legacy_tuple, extended_tuple)}` — обе формы, допустимые на приёме |
| `CaptureRowReader.checksum_mass_fine_g` | — | `Decimal \| None`; `None` при легаси-заголовке (колонки нет), иначе аккумулятор `Decimal`, начинающийся с `0` |

`CaptureRowReader._columns` перестаёт быть выведенным напрямую из `COLUMNS_BY_GRAIN[grain]` ДО чтения
заголовка — вместо этого он определяется ПОСЛЕ успешного сопоставления фактического заголовка с
одним из двух допустимых вариантов (см. research.md §1). Обратная связь «какой вариант выбран» также
определяет, инициализируется ли `checksum_mass_fine_g` как `None` (легаси) или как `Decimal("0")`
(расширенный) — до чтения первой строки данных.

Строки, разобранные при легаси-заголовке, не несут ключа `mass_fine_g` вовсе (как сегодня строки
`summary` не несут ключей `COLUMNS_DETAIL_EXTRA`) — состав ключей внутри одной публикации остаётся
одинаковым для всех строк, это условие пакетной вставки уже существует и не меняется.

## Чтение (`src/app/capture/queries.py`, `src/app/routers/capture.py`)

| Функция | Изменение |
|---|---|
| `row_to_jsonable` | переключается на итерацию по `COLUMNS_SUMMARY_EXTENDED` вместо `COLUMNS_SUMMARY` (research.md §8) — тем самым отдаёт `mass_fine_g` для строк обеих гранулярностей, включая строки, принятые легаси-заголовком (значение `None` → JSON `null`) |
| `batch_to_jsonable` | `checksums` получает третий ключ `mass_fine_g` (через тот же `_decimal()`) |
| `routers/capture.py::_accepted_to_jsonable` | `checksums` получает третий ключ `mass_fine_g` |
| сериализация позиций аудита удаления (роутер `GET /capture/purge-runs`) | `checksums` получает третий ключ `mass_fine_g` |

## Запись/удаление (`src/app/capture/writer.py`, `src/app/capture/purge.py`)

| Функция | Изменение |
|---|---|
| `build_batch_values` | добавляет `"checksum_mass_fine_g": meta.checksum_mass_fine_g` |
| `_verify_structure` | третья пара сравнения (research.md §4) |
| `_resolve_existing` | третья пара в `mismatched` (research.md §4, закрывает Clarifications spec.md) |
| `purge._item_values` | добавляет `"checksum_mass_fine_g": version.checksum_mass_fine_g` — **единственное изменение слоя исполнения удаления**, без которого FR-009 не выполняется (ADR-0006, поправка 2) |

## Контракт (внешний, версионируется отдельно — см. `contracts/`)

- `capture-csv-format.md`: 1.0.0 → **1.1.0** (MINOR — новая необязательная мера, оба формата
  заголовка описаны explicitly).
- `capture-load-endpoint.md`: пример ответа получает третий ключ `checksums.mass_fine_g`; новых кодов
  отказа не вводится (research.md §4).
- `capture-read-endpoints.md`: примеры ответов `GET /capture/batches` и `GET /capture/batches/rows`
  получают `mass_fine_g`.
- `capture-purge-endpoints.md` (F8.2, `specs/009-.../contracts/`): пример ответа получает
  `checksums.mass_fine_g`.

## Уведомление потребителей (принцип I, условие «б») — уточнено при реализации

**НЕ `docs/consumer-guide.md`** — этот документ адресован потребителям ПЛАНОВОГО регистра,
читающим его напрямую по SQL (принцип I называет это условие явно: «поскольку путь чтения —
прямой SQL»). Регистр захвата читается/пишется через HTTP API, и его потребитель (ФинПлан,
владелец-поставщик данных) уведомляется историей версий ВНУТРИ контрактных документов —
`specs/008-registr-zahvata-vyborki/contracts/capture-csv-format.md` (1.1.0),
`capture-load-endpoint.md` (1.1.0), `capture-read-endpoints.md` (1.2.0) и
`specs/009-retenciya-registra-zahvata/contracts/capture-purge-endpoints.md` (1.1.0) — все четыре
обновлены на Phase 1 планирования этого же окна, до реализации. Условие «б» удовлетворено этим,
а не отдельной правкой `docs/consumer-guide.md`.

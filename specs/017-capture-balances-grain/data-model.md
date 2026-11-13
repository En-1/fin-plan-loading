# Data Model — приём зерна `balances` (Phase 1)

**Фича**: 017-capture-balances-grain · **Дата**: 2026-11-13 · Спека: [spec.md](spec.md)

Изменения схемы — одна миграция `0011_capture_balances` (`Revises: 0010_capture_mass_fine`).
Новых таблиц, индексов и внешних ключей нет. Решения и альтернативы — [research.md](research.md)
§4–§5.

## 1. `capture_row` — схема

Новые колонки (nullable у всех зерн, без DEFAULT, без бэкфилла):

| Колонка | Тип (ORM / MS SQL) | Смысл (контракт §4.6) |
|---|---|---|
| `series_ref` | `_ref_type()` = `LargeBinary(16)` / `binary(16)` | `СерияНоменклатуры`; пустая — сентинел `0x00…00` |
| `warehouse_ref` | `LargeBinary(16)` / `binary(16)` | `Склад` |
| `warehouse_rest_ref` | `LargeBinary(16)` / `binary(16)` | `СкладОст` (для «Пути» — получатель); пустая — сентинел |
| `wh_type` | `Unicode(30)` / `nvarchar(30)` | `ТипСклад` — обязательна у balances |
| `wh_type_rest` | `Unicode(30)` / `nvarchar(30)` | `ТипСкладОст` — NULL допустим («Пути» без получателя) |

Существующие колонки, меняющие nullability (ради balances; компенсация — CHECK):

| Колонка | Было | Стало |
|---|---|---|
| `channel` | NOT NULL | NULL |
| `analytic_group_code` | NOT NULL | NULL |
| `analytic_group_name` | NOT NULL | NULL |

У строк `summary`/`detail` перечисленные колонки остаются заполненными по требованиям приёма
парсера; NULL у них появляется только у строк `balances` — форму держит расширенный CHECK.

### CHECK `ck_capture_row_grain_matches_references` (заменяется, то же имя)

```text
(grain = 'summary' AND request_ref IS NULL AND plan_ref IS NULL
                   AND cw_ref IS NULL AND nomenclature_ref IS NULL)
OR (grain = 'detail' AND request_ref IS NOT NULL AND plan_ref IS NOT NULL
                     AND cw_ref IS NOT NULL AND nomenclature_ref IS NOT NULL)
OR (grain = 'balances'
    AND channel IS NULL AND analytic_group_code IS NULL AND analytic_group_name IS NULL
    AND mass_fine_g IS NULL
    AND request_ref IS NULL AND request_name IS NULL AND plan_ref IS NULL
    AND plan_name IS NULL AND cw_ref IS NULL AND cw_name IS NULL AND plan_type_name IS NULL
    AND nomenclature_ref IS NOT NULL
    AND series_ref IS NOT NULL AND warehouse_ref IS NOT NULL AND warehouse_rest_ref IS NOT NULL
    AND wh_type IS NOT NULL)
```

`wh_type_rest` — вне ограничений (NULL и значения законны). Текст дублируется в
`src/db/models.py::CaptureRow.__table_args__` — существующий паттерн 0009 (миграции
самодостаточны, модель отражает ту же форму).

Форма строки по зерну (полная таблица; «—» = колонки нет на гранулярности, парсер пишет NULL,
в ответе чтения ключа нет):

| Колонка | summary | detail | balances |
|---|---|---|---|
| `period`, `source_code`, `use_flag`, `qty_pcs`, `mass_g`, `contract_type_d` | знач. | знач. | знач. |
| `channel`, `analytic_group_code`, `analytic_group_name` | NOT NULL | NOT NULL | NULL |
| `mass_fine_g` | мера объявлена: знач./NULL-строки | знач./NULL-строки | NULL (не объявлена) |
| `request_ref/name`, `plan_ref/name`, `cw_ref/name`, `plan_type_name` | NULL | refs NOT NULL, имена свободны | NULL |
| `nomenclature_ref` | NULL | NOT NULL | NOT NULL (сентинел допустим) |
| `series_ref`, `warehouse_ref`, `warehouse_rest_ref` | — | — | NOT NULL (сентинел допустим) |
| `wh_type` | — | — | NOT NULL |
| `wh_type_rest` | — | — | NULL или значение |

## 2. `capture_batch`, `capture_purge_item` — без изменений схемы

- `grain` — `Unicode(10)`: литерал `balances` (8 симв.) помещается; `UNIQUE(as_of, grain)` уже
  даёт идемпотентность нового зерна без изменений.
- `checksum_mass_fine_g` у версий balances — NULL («мера не объявлена», ADR-0006); в аудит
  удаления переносится тем же путём, что существующие суммы (NULL → NULL), код аудита не
  меняется.
- `capture_purge_run` — колонок под третий лимит НЕТ, мандат аудит не трогает;
  `balances_limit` живёт в конфиге/запросе/плане/ответе (research.md §7, backlog).

## 3. Доменные типы и константы (`src/app/capture/`)

**models.py**
- `GRAIN_BALANCES = "balances"`; `GRAINS = (GRAIN_SUMMARY, GRAIN_DETAIL, GRAIN_BALANCES)` —
  meta-валидация, фильтры чтения и сообщения об отказе обновляются сами из перечня.
- `PurgePlan.balances_limit: int | None`, `PurgeOutcome.balances_limit: int | None`.
- `validate_purge_params(*, chunk_rows, summary_limit=None, detail_limit=None,
  balances_limit=None)` — третий лимит теми же правилами (≥1, ≤ INT-предела).

**csv_reader.py**
- `COLUMNS_BALANCES` — 13 колонок в порядке образца соседей (research.md §1).
- `HEADER_VARIANTS_BY_GRAIN[GRAIN_BALANCES] = (COLUMNS_BALANCES, COLUMNS_BALANCES)`.
- `MASS_FINE_DECLARED_BY_GRAIN: dict[str, bool]` — объявленность меры по зерну
  (summary/detail — True, balances — False); управляет стартом аккумулятора в `_read_header`
  и отказом НЕ-пустой ячейки (research.md §1–§2).
- `REF_COLUMNS` += `series_ref`, `warehouse_ref`, `warehouse_rest_ref`.
- `TEXT_LIMITS` += `wh_type: 30`, `wh_type_rest: 30`; `REQUIRED_TEXT` += `wh_type`.
- `NULLABLE_TEXT: frozenset[str] = {"wh_type_rest"}` — пустая ячейка → `None` (research.md §3).
- `_build_row` для balances: явные `None` не-провода (`channel`, `analytic_*`, 8 detail-полей);
  трекинг `unknown_analytic_group_codes` — только для зерн с колонкой в проводе.

**queries.py**
- `RESPONSE_COLUMNS_BY_GRAIN` — карта колонок ответа по зерну (research.md §6);
  `row_to_jsonable` — один цикл по карте.

**config.py**
- `capture_retention_balances_limit: int = 6` (факт 346 516 строк; §7.1/§8.3 ТЗ).

**retention.py / routers/capture.py**
- `plan_retention` — третий проход цикла; `RetentionRequest.balances_limit` (StrictInt);
  `_outcome_to_jsonable` → `limits.balances`; описание `GrainParam` упоминает три зерна.

## 4. Правила валидации (приём; граница §6.5 ТЗ — структура, не бизнес-смысл)

| Правило | Источник | Отказ |
|---|---|---|
| `meta.grain ∈ {summary, detail, balances}` | REQ-1 | `422 meta_invalid` |
| заголовок balances = фиксированные 13 колонок | FR-005 | `422 header_mismatch` |
| `period` — дата ISO; `contract_type_d`/`use_flag` ∈ {0,1} | существующие правила | `422 row_invalid` |
| `source_code`, `wh_type` — непустые, ≤ 20/30 симв. | FR-006 | `422 row_invalid` |
| `wh_type_rest` ≤ 30; пустая → NULL | FR-006 | `422 row_invalid` (переполнение) |
| 4 ссылки — 32 hex (пустая = 32 нуля) | FR-006, §4.2.2 | `422 row_invalid` |
| `qty_pcs`, `mass_g` — неотрицательные NUMERIC(18,3) | существующие | `422 row_invalid` |
| `mass_fine_g`: пустая → NULL; НЕ-пустая у balances | FR-007 | `422 row_invalid` |
| `checksums`: `qty_pcs`, `mass_g` обязательны строкой; `mass_fine_g` — опционален; прочие ключи игнорируются | §8.1 ТЗ, FR-009 | `422 meta_invalid` / `checksum_mismatch` |
| `row_count` ∈ [1, 1 000 000] | существующее | `422 meta_invalid` |
| повтор `(as_of, grain)`: отпечаток/характеристики | FR-004 | `409 fingerprint_conflict` / `checksum_conflict` |

НЕ проверяется (владение зерна у соседей): `period = as_of`, состав `source_code`,
`zero_mass_rows`, INV-B*, `use_flag = 1`.

## 5. Состояния и жизненный цикл

Без изменений: версии `accepted → purging → purged`; balances входит в те же переходы через
`(as_of, grain)` — ретенция отбирает её третьим лимитом, исполнение и аудит работают по
кандидатам без знания о зерне.

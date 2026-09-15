# Снимок схемы БД

Механический снимок для пакета `scripts/export-external-context.sh` (внешняя LLM). Только
структура: имена таблиц и колонок. **Данных нет, только схема** — ни один `SELECT` по строкам
пользовательских/бизнес-таблиц не выполнялся; единственные запросы к самой БД — два метазапроса
к `sys.tables`/`sys.schemas` (см. «Что не вошло»), тоже не данные приложения.

Дата снятия: 2026-09-15.
Источник: MCP-серверы проекта `mssql` и `mssql_src` (`list_databases`, `list_tables`,
`describe_table`, `get_relationships`).

## Базы

| MCP-сервер | База | Сервер СУБД | Логин | Роль для проекта |
|---|---|---|---|---|
| `mssql` | `app_fin_plan_db` | `SRV-DEV` (MS SQL Server 2019, 15.0.2000.5) | read-only, см. `.mcp.json` | **своя БД сервиса** — единственная, которую читает/пишет код `fin-plan` (`docs/architecture-brief.md`) |
| `mssql_src` | `bigsoft5_bi_storage` | `POWERBIDB\POWERBIDB` (MS SQL Server 2019, 15.0.2000.5) | read-only, см. `.mcp.json` | внешний источник (1С): зеркало-справочник `dict_analytic_group` заполнено разовым seed'ом из `Справочники.АналитическиеГруппы` в миграции `0002` — не runtime-запросом |
| `mssql_src` | `eagle_bi_storage` | `POWERBIDB\POWERBIDB` (MS SQL Server 2019, 15.0.2000.5) | read-only, см. `.mcp.json` | назначение для проекта не установлено — видна тем же логином, ни в одной миграции и ни в `docs/architecture-brief.md` не упомянута |

Баз всего: **3** (не считая системных).

## Что не вошло

- **Системные базы** `master`, `msdb`, `tempdb` на обоих серверах — исключены как не относящиеся к
  контуру проекта (`isSystem: true` в ответе `list_databases`).
- **Другие схемы** — не пропуск: проверено метазапросом `sys.tables`/`sys.schemas` на каждой из
  трёх баз, во всех трёх таблицы существуют только в схеме `dbo`.
- **`bigsoft5_bi_storage`/`eagle_bi_storage` — только счётчики и одна используемая таблица, не
  полный список.** Ярус 2 (колонки) для них не снимался: это внешние базы, к которым код сервиса
  программно не обращается, кроме одноразового seed'а. Полный ярус 1 (512+30 имён без колонок) и
  ярус 2 по 23 читаемым таблицам `bigsoft5` — в `ФинПлан/docs/db-schema-dump.md`; дублировать здесь
  не стали, чтобы не носить в loader каталог, который ему не нужен (см. «Ярус 1» ниже). **Дедупликация
  внесена постфактум мета-чатом 2026-09-15** — в исходном мандате этой записки предмета не было.
- **`eagle_bi_storage` — находка сверх мандата этой записки**, не работа: назначение для fin-plan
  не установлено. Строка в `docs/backlog.md`.
- **`alembic_version`** — в `app_fin_plan_db` есть, включена в ярус 2 (1 колонка), хотя саму
  таблицу создаёт alembic, а не ручная миграция репозитория.

## Ярус 1 — полный список таблиц

### `app_fin_plan_db` — 18 таблиц (схема `dbo`)

```
alembic_version
capture_batch
capture_purge_item
capture_purge_run
capture_row
dict_analytic_group
dict_budget_item
dict_cfo
dict_currency
dict_plan_contract_type
dict_plan_direction
dict_plan_indicator
dict_plan_kind
dict_plan_measure
load_batch
plan_batch_purge
plan_indicator_measure
plan_output_fact
```

### `bigsoft5_bi_storage` — 512 таблиц, `eagle_bi_storage` — 30 таблиц (схема `dbo` у обеих)

Оба — внешний источник 1С (реплика через тот же MCP-сервер `mssql`, что и у ФинПлана). Полные списки
таблиц урезаны здесь намеренно (Ш12, сверка мета-чатом 2026-09-15): loader реально использует из всей
этой пары **одну** таблицу и то разовым seed'ом, не runtime-запросом —

```
Справочники.АналитическиеГруппы
```

— заполняет `dict_analytic_group` при миграции `0002` (`docs/architecture-brief.md`). Ничего из
`eagle_bi_storage` проектом не используется вовсе.

**Полный каталог обеих баз (512+30 имён, без колонок) и колонки читаемых таблиц (23 из bigsoft5) —**
**в `ФинПлан/docs/db-schema-dump.md`, снят тем же MCP в тот же день.** Дублировать здесь незачем:
loader этот каталог не читает, а если он проекту когда-нибудь понадобится шире одной таблицы —
переснять по обеим базам заново, а не копировать чужой снимок (он мог устареть).

## Ярус 2 — колонки (`app_fin_plan_db`)

Источник миграций: `migrations/versions/0001`…`0007` (весь состав, реально применённый к базе —
не только диапазон 0002–0006 из мандата этой записки: 0001 и 0007 тоже создают таблицы, которые
сервис читает/пишет, что подтверждено `describe_table` по факту). Тип, `NULL`/`NOT NULL`,
значение по умолчанию (DEFAULT) и первичный/внешний ключ — как в БД сейчас.

### `alembic_version`

| Колонка | Тип | Null | Default | Ключ |
|---|---|---|---|---|
| version_num | varchar(32) | NOT NULL | — | PK |

### `dict_cfo`

| Колонка | Тип | Null | Default | Ключ |
|---|---|---|---|---|
| id | int | NOT NULL | — | PK |
| code | nvarchar(50) | NOT NULL | — | UNIQUE |
| name | nvarchar(255) | NOT NULL | — | |
| parent_code | nvarchar(50) | NULL | — | |
| is_active | bit | NOT NULL | 1 | |
| created_at | datetime | NOT NULL | getdate() | |
| updated_at | datetime | NOT NULL | getdate() | |

### `dict_budget_item`

| Колонка | Тип | Null | Default | Ключ |
|---|---|---|---|---|
| id | int | NOT NULL | — | PK |
| code | nvarchar(50) | NOT NULL | — | UNIQUE |
| name | nvarchar(255) | NOT NULL | — | |
| kind | nvarchar(20) | NOT NULL | 'expense' | |
| group_name | nvarchar(255) | NULL | — | |
| is_active | bit | NOT NULL | 1 | |
| created_at | datetime | NOT NULL | getdate() | |
| updated_at | datetime | NOT NULL | getdate() | |

### `dict_currency`

| Колонка | Тип | Null | Default | Ключ |
|---|---|---|---|---|
| id | int | NOT NULL | — | PK |
| code | nvarchar(3) | NOT NULL | — | UNIQUE |
| name | nvarchar(255) | NOT NULL | — | |
| symbol | nvarchar(10) | NULL | — | |
| is_active | bit | NOT NULL | 1 | |
| created_at | datetime | NOT NULL | getdate() | |
| updated_at | datetime | NOT NULL | getdate() | |

### `dict_plan_indicator`

| Колонка | Тип | Null | Default | Ключ |
|---|---|---|---|---|
| id | int | NOT NULL | — | PK |
| code | nvarchar(50) | NOT NULL | — | UNIQUE |
| name | nvarchar(255) | NOT NULL | — | |
| is_active | bit | NOT NULL | 1 | |
| created_at | datetime | NOT NULL | getdate() | |
| updated_at | datetime | NOT NULL | getdate() | |

### `dict_plan_kind`

| Колонка | Тип | Null | Default | Ключ |
|---|---|---|---|---|
| id | int | NOT NULL | — | PK |
| code | nvarchar(50) | NOT NULL | — | UNIQUE |
| name | nvarchar(255) | NOT NULL | — | |
| is_active | bit | NOT NULL | 1 | |
| created_at | datetime | NOT NULL | getdate() | |
| updated_at | datetime | NOT NULL | getdate() | |

### `dict_plan_direction`

| Колонка | Тип | Null | Default | Ключ |
|---|---|---|---|---|
| id | int | NOT NULL | — | PK |
| code | nvarchar(50) | NOT NULL | — | UNIQUE |
| name | nvarchar(255) | NOT NULL | — | |
| is_active | bit | NOT NULL | 1 | |
| created_at | datetime | NOT NULL | getdate() | |
| updated_at | datetime | NOT NULL | getdate() | |

### `dict_analytic_group`

Зеркало `bigsoft5_bi_storage.dbo.Справочники.АналитическиеГруппы` (разовый seed, не runtime-sync).

| Колонка | Тип | Null | Default | Ключ |
|---|---|---|---|---|
| id | int | NOT NULL | — | PK |
| code | nvarchar(5) | NOT NULL | — | UNIQUE |
| name | nvarchar(255) | NOT NULL | — | |
| is_active | bit | NOT NULL | 1 | |
| created_at | datetime | NOT NULL | getdate() | |
| updated_at | datetime | NOT NULL | getdate() | |

### `dict_plan_contract_type`

| Колонка | Тип | Null | Default | Ключ |
|---|---|---|---|---|
| id | int | NOT NULL | — | PK |
| code | nvarchar(50) | NOT NULL | — | UNIQUE |
| name | nvarchar(255) | NOT NULL | — | |
| is_active | bit | NOT NULL | 1 | |
| created_at | datetime | NOT NULL | getdate() | |
| updated_at | datetime | NOT NULL | getdate() | |

### `dict_plan_measure`

| Колонка | Тип | Null | Default | Ключ |
|---|---|---|---|---|
| id | int | NOT NULL | — | PK |
| code | nvarchar(50) | NOT NULL | — | UNIQUE |
| name | nvarchar(255) | NOT NULL | — | |
| unit | nvarchar(50) | NOT NULL | — | |
| is_additive | bit | NOT NULL | 1 | |
| is_active | bit | NOT NULL | 1 | |
| created_at | datetime | NOT NULL | getdate() | |
| updated_at | datetime | NOT NULL | getdate() | |

### `plan_indicator_measure`

| Колонка | Тип | Null | Default | Ключ |
|---|---|---|---|---|
| indicator_code | nvarchar(50) | NOT NULL | — | PK, FK → `dict_plan_indicator.code` |
| measure_code | nvarchar(50) | NOT NULL | — | PK, FK → `dict_plan_measure.code` |
| created_at | datetime | NOT NULL | getdate() | |
| updated_at | datetime | NOT NULL | getdate() | |

### `load_batch`

| Колонка | Тип | Null | Default | Ключ |
|---|---|---|---|---|
| id | bigint | NOT NULL | — | PK |
| loaded_at | datetime2 | NOT NULL | sysdatetime() | |
| loaded_by | nvarchar(255) | NOT NULL | — | |
| source_file | nvarchar(400) | NOT NULL | — | |
| param_year | int | NOT NULL | — | |
| param_plan_kind | nvarchar(50) | NOT NULL | — | |
| as_of | date | NULL | — | |
| row_count | int | NOT NULL | — | |
| status | nvarchar(20) | NOT NULL | — | |
| capture_id | bigint | NULL | — | FK → `capture_batch.capture_id` |
| mapping_version | nvarchar(50) | NULL | — | |
| rows_purged_at | datetime2 | NULL | — | |

### `plan_output_fact`

Уникальный ключ версии: `uq_plan_output_fact_version` (`load_batch_id`, `period`, `indicator_code`,
`plan_kind_code`, `direction_code`, `analytic_group_code`, `contract_type_code`).

| Колонка | Тип | Null | Default | Ключ |
|---|---|---|---|---|
| id | bigint | NOT NULL | — | PK |
| period | date | NOT NULL | — | |
| indicator_code | nvarchar(50) | NOT NULL | — | FK → `dict_plan_indicator.code` |
| plan_kind_code | nvarchar(50) | NOT NULL | — | FK → `dict_plan_kind.code` |
| direction_code | nvarchar(50) | NOT NULL | — | FK → `dict_plan_direction.code` |
| analytic_group_code | nvarchar(5) | NOT NULL | — | FK → `dict_analytic_group.code` |
| mass_g | numeric(18,2) | NULL | — | |
| load_batch_id | bigint | NOT NULL | — | FK → `load_batch.id` |
| contract_type_code | nvarchar(50) | NOT NULL | 'С покупателем' | FK → `dict_plan_contract_type.code` |
| revenue | numeric(18,2) | NULL | — | |
| margin | numeric(18,2) | NULL | — | |
| turnover_months | numeric(9,2) | NULL | — | |

### `capture_batch`

Уникальный ключ: (`as_of`, `grain`).

| Колонка | Тип | Null | Default | Ключ |
|---|---|---|---|---|
| capture_id | bigint | NOT NULL | — | PK |
| as_of | datetime2(6) | NOT NULL | — | |
| grain | nvarchar(10) | NOT NULL | — | |
| fingerprint | nvarchar(64) | NOT NULL | — | |
| row_count | int | NOT NULL | — | |
| checksum_qty_pcs | numeric(28,3) | NOT NULL | — | |
| checksum_mass_g | numeric(28,3) | NOT NULL | — | |
| status | nvarchar(20) | NOT NULL | — | |
| loaded_at | datetime2 | NOT NULL | sysdatetime() | |
| loaded_by | nvarchar(255) | NOT NULL | — | |
| unknown_group_codes | nvarchar(max) | NULL | — | |
| source_diagnostics | nvarchar(max) | NULL | — | |
| rows_purged_at | datetime2 | NULL | — | |

### `capture_row`

Кластерный PK `(capture_id, row_no)`. FK на `dict_analytic_group` сознательно нет (захват
неизменяем, справочник изменяем — докстринг `migrations/versions/0004_capture_register.py`).

| Колонка | Тип | Null | Default | Ключ |
|---|---|---|---|---|
| capture_id | bigint | NOT NULL | — | PK, FK → `capture_batch.capture_id` |
| row_no | int | NOT NULL | — | PK |
| period | date | NOT NULL | — | |
| channel | nvarchar(30) | NOT NULL | — | |
| analytic_group_code | nvarchar(5) | NOT NULL | — | |
| analytic_group_name | nvarchar(150) | NOT NULL | — | |
| source_code | nvarchar(20) | NOT NULL | — | |
| contract_type_d | bit | NOT NULL | — | |
| use_flag | bit | NOT NULL | — | |
| qty_pcs | numeric(18,3) | NOT NULL | — | |
| mass_g | numeric(18,3) | NOT NULL | — | |
| request_ref | binary(16) | NULL | — | |
| request_name | nvarchar(200) | NULL | — | |
| plan_ref | binary(16) | NULL | — | |
| plan_name | nvarchar(200) | NULL | — | |
| cw_ref | binary(16) | NULL | — | |
| cw_name | nvarchar(200) | NULL | — | |
| nomenclature_ref | binary(16) | NULL | — | |
| plan_type_name | nvarchar(150) | NULL | — | |

### `capture_purge_run`

| Колонка | Тип | Null | Default | Ключ |
|---|---|---|---|---|
| run_id | bigint | NOT NULL | — | PK |
| operation | nvarchar(20) | NOT NULL | — | |
| mode | nvarchar(10) | NOT NULL | — | |
| started_at | datetime2 | NOT NULL | sysdatetime() | |
| finished_at | datetime2 | NULL | — | |
| requested_by | nvarchar(255) | NOT NULL | — | |
| summary_limit | int | NULL | — | |
| detail_limit | int | NULL | — | |
| chunk_rows | int | NOT NULL | — | |
| versions_purged | int | NULL | — | |
| versions_skipped | int | NULL | — | |
| rows_deleted | int | NULL | — | |

### `capture_purge_item`

PK составной `(run_id, capture_id)`. На `capture_id` внешнего ключа **сознательно нет** — аудит
должен пережить удаление версии захвата (докстринг `migrations/versions/0005_capture_purge.py`).

| Колонка | Тип | Null | Default | Ключ |
|---|---|---|---|---|
| run_id | bigint | NOT NULL | — | PK, FK → `capture_purge_run.run_id` |
| capture_id | bigint | NOT NULL | — | PK (без FK) |
| action | nvarchar(20) | NOT NULL | — | |
| skip_reason | nvarchar(30) | NULL | — | |
| pinned_refs | int | NULL | — | |
| rows_planned | int | NOT NULL | — | |
| rows_deleted | int | NOT NULL | — | |
| as_of | datetime2(6) | NOT NULL | — | |
| grain | nvarchar(10) | NOT NULL | — | |
| fingerprint | nvarchar(64) | NOT NULL | — | |
| row_count | int | NOT NULL | — | |
| checksum_qty_pcs | numeric(28,3) | NOT NULL | — | |
| checksum_mass_g | numeric(28,3) | NOT NULL | — | |

### `plan_batch_purge`

FK на `load_batch` **есть** (в отличие от `capture_purge_item`) — версия планового регистра не
удаляется целиком, поэтому ключ технически закрепляет это требование (докстринг
`migrations/versions/0007_plan_batch_purge.py`).

| Колонка | Тип | Null | Default | Ключ |
|---|---|---|---|---|
| purge_id | bigint | NOT NULL | — | PK |
| load_batch_id | bigint | NOT NULL | — | FK → `load_batch.id` |
| mode | nvarchar(10) | NOT NULL | — | |
| requested_by | nvarchar(255) | NOT NULL | — | |
| started_at | datetime2 | NOT NULL | sysdatetime() | |
| finished_at | datetime2 | NULL | — | |
| chunk_rows | int | NOT NULL | — | |
| rows_total | int | NOT NULL | — | |
| rows_in_current_plan | int | NOT NULL | — | |
| tuples_reverting | int | NOT NULL | — | |
| tuples_disappearing | int | NOT NULL | — | |
| rows_deleted | int | NULL | — | |
| resumed | bit | NOT NULL | 0 | |

## Внешние ключи (`app_fin_plan_db`)

Снято через `get_relationships` — совпадает с таблицей ярусов выше, приведено отдельно для
удобства чтения графа зависимостей:

```
capture_purge_item.run_id        → capture_purge_run.run_id
capture_row.capture_id           → capture_batch.capture_id
load_batch.capture_id            → capture_batch.capture_id
plan_batch_purge.load_batch_id   → load_batch.id
plan_indicator_measure.indicator_code → dict_plan_indicator.code
plan_indicator_measure.measure_code   → dict_plan_measure.code
plan_output_fact.analytic_group_code  → dict_analytic_group.code
plan_output_fact.contract_type_code   → dict_plan_contract_type.code
plan_output_fact.direction_code       → dict_plan_direction.code
plan_output_fact.indicator_code       → dict_plan_indicator.code
plan_output_fact.load_batch_id        → load_batch.id
plan_output_fact.plan_kind_code       → dict_plan_kind.code
```

---

**Данных нет, только схема.** Ни разу не выполнялся `SELECT` по строкам пользовательских таблиц;
единственные запросы к БД, помимо `list_tables`/`describe_table`/`get_relationships`, — два
метазапроса к `sys.tables`/`sys.schemas` для подтверждения состава схем (см. «Что не вошло»).

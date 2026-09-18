# Data Model: Гигиена схемы регистра захвата

Обе сущности существуют с F8.1 (`specs/008-registr-zahvata-vyborki`); эта фича не добавляет и не
убирает бизнес-атрибуты — только физическую целостность и физическое хранение. Курсивом — то, что
меняется этой фичей; остальные атрибуты приведены для контекста связи, не переопределяются.

## `CaptureBatch` (`capture_batch`)

| Атрибут | Тип | Было | Стало |
|---|---|---|---|
| `capture_id` | BIGINT, PK | как есть | как есть |
| `as_of` | DATETIME2(6) | как есть | как есть |
| `grain` | `Unicode(10)` NOT NULL | уникален только в паре `(as_of, grain)` | **приобретает вторую уникальность — `(capture_id, grain)`** (тривиальна: `capture_id` уже PK, пара автоматически уникальна; констрейнт нужен не как ограничение данных, а как ЦЕЛЬ составного внешнего ключа) |
| … остальные (`fingerprint`, `row_count`, контрольные суммы, `status`, `loaded_at`, `loaded_by`, `unknown_group_codes`, `source_diagnostics`, `rows_purged_at`) | без изменений | без изменений | без изменений |

Индексы `capture_batch` (`PK` кластерный, `uq_capture_batch_as_of_grain`,
`ix_capture_batch_grain_as_of`) — *приобретают `data_compression = PAGE`* на MS SQL. Состав и порядок
колонок индексов не меняется.

## `CaptureRow` (`capture_row`)

| Атрибут | Тип | Было | Стало |
|---|---|---|---|
| `capture_id` | BIGINT, PK, часть FK | FK одноколоночный на `capture_batch.capture_id` | **часть составного FK** `(capture_id, grain) → capture_batch(capture_id, grain)`; одноколоночный FK `fk_capture_row_batch` удаляется как избыточный (составной покрывает ту же гарантию, см. `research.md` §2) |
| `row_no` | INTEGER, PK | как есть | как есть |
| **`grain`** | `Unicode(10)` **NEW** | *не существовала* | **новая колонка, NOT NULL после бэкфилла**; денормализованная копия гранулярности версии-родителя. Не входит ни в один JSON-ответ API (`row_to_jsonable` перечисляет колонки явным списком — см. `plan.md`, Constitution Check) |
| `period`, `channel`, `analytic_group_code`, `analytic_group_name`, `source_code`, `contract_type_d`, `use_flag`, `qty_pcs`, `mass_g` | без изменений | обязательны у обеих гранулярностей | без изменений |
| `request_ref`, `request_name`, `plan_ref`, `plan_name`, `cw_ref`, `cw_name`, `nomenclature_ref`, `plan_type_name` | без изменений | опциональны, держится кодом приёма | **впервые защищены на уровне БД** ограничением `ck_capture_row_grain_matches_references` (см. ниже); nullability колонок не меняется — меняется то, что комбинация `grain` + состояние этих колонок теперь ПРОВЕРЯЕТСЯ |

### Новое ограничение целостности

```
ck_capture_row_grain_matches_references:
  (grain = 'summary' AND request_ref IS NULL AND plan_ref IS NULL
                     AND cw_ref IS NULL AND nomenclature_ref IS NULL)
  OR
  (grain = 'detail'  AND request_ref IS NOT NULL AND plan_ref IS NOT NULL
                     AND cw_ref IS NOT NULL AND nomenclature_ref IS NOT NULL)
```

Наименования (`request_name`, `plan_name`, `cw_name`, `plan_type_name`) СОЗНАТЕЛЬНО не входят —
у них собственная (более слабая) конвенция `NULL`-допустимости, зафиксированная постановкой §4.4 и
не меняющаяся этой фичей.

Индексы `capture_row` (`PK` кластерный, `ix_capture_row_source`) — *приобретают `data_compression =
PAGE`* на MS SQL.

## Инвариант, который эта модель делает структурным

**«Строка захвата несёт ту же гранулярность, что её версия».** До фичи — держится формой транспорта
одного клиента (`csv_reader.COLUMNS_BY_GRAIN` физически не несёт `detail`-колонок в `summary`-файле,
а `detail`-файл требует все четыре ссылки заполненными форматом входа). После фичи — держится СХЕМОЙ:
рассинхрон копии `grain` с родителем невозможен по конструкции (составной FK), а несовпадение формы
строки с её `grain` отклоняется `CHECK`. Второй писатель, ручной DML или ошибка в будущей раскладке
колонок теперь получают отказ базы данных, а не тихо испорченную выборку.

## Затронутый путь записи

`CaptureRow`, вставляемый `app.capture.writer.publish_capture`, обязан нести `grain` начиная с этой
миграции (см. `research.md` §7) — иначе первая же публикация после релиза нарушает `NOT NULL`.

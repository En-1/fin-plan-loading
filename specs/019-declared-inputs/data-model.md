# Data Model — регистр объявленных входов (Phase 1)

**Фича**: 019-declared-inputs · **Дата**: 2026-11-17 · Типы — SQLAlchemy-литералы;
миграция — единственный источник боевой схемы (принцип V), модели сверяются тестом.

Хелперы `db/models.py` переиспользуются: `_bigint_identity()` (BIGINT IDENTITY / INTEGER
sqlite), `_loaded_at_type()` (DATETIME2 / DATETIME).

## 1. `declared_input_batch` — заголовок версии (append-only)

Одна запись = одна партия правок оператора. Образец — `capture_batch` (кто/когда/статус/
число строк), без отпечатка содержимого — ключ идемпотентности здесь клиентский.

| Колонка | Тип | NULL | Комментарий |
|---|---|---|---|
| `id` | `_bigint_identity()` PK | нет | версия |
| `client_ref` | `Unicode(64)` UNIQUE `uq_declared_input_batch_client_ref` | нет | ключ отправки; идемпотентность |
| `row_count` | `Integer` | нет | сверено с фактически вставленными строками |
| `status` | `Unicode(20)` | нет | `accepted` (поле аудита, точка расширения) |
| `loaded_at` | `_loaded_at_type()`, `server_default=func.now()` | нет | время СУБД |
| `loaded_by` | `Unicode(255)` | нет | из токена, обрезка по образцу `writer` |

Индекс: `ix_declared_input_batch_loaded_at (loaded_at)` — список версий свежие-первыми.

## 2. `declared_input_row` — строка величины (immutable после записи)

Одна строка = согласованный АБСОЛЮТ на полном ключе. PK `(batch_id, row_no)` по образцу
`capture_row` (кластерность + детерминированная пагинация); `row_no` — порядковый номер в
опубликованной пачке, с 1.

| Колонка | Тип | NULL | Комментарий |
|---|---|---|---|
| `batch_id` | `_bigint_identity()` PK, FK → `declared_input_batch.id` | нет | версия-родитель |
| `row_no` | `Integer` PK | нет | порядок в пачке |
| `period` | `Date` | нет | период ВЫПУСКА (первый день месяца, валидация приёма) |
| `request_period` | `Date` | нет | вторая ось Р-8: период ПОЛУЧЕНИЯ заявки; = `period` у корректировки, ≠ у переноса |
| `direction_code` | `Unicode(50)`, FK → `dict_plan_direction.code` | нет | тот же справочник, что у плана |
| `analytic_group_code` | `Unicode(5)`, FK → `dict_analytic_group.code` | нет | тот же справочник |
| `mass_g` | `Numeric(18,3)`, `CHECK (period = request_period) OR (mass_g > 0)` (миграция 0018) | нет | корректировка — аддитивная ДЕЛЬТА (знак допустим, 0 = отмена); перенос — итог-абсолют, строго > 0 |
| `origin` | `Unicode(10)`, `CHECK origin IN ('manual','calculated')` | нет | Р-1; Ш6.1 пишет `manual` |
| `capture_id` | `_bigint_identity()`, FK → `capture_batch.capture_id` | нет | Р-3 (1/2): слепок витрины факта заявок целиком |
| `load_batch_id` | `_bigint_identity()`, FK → `load_batch.id` | нет | Р-3 (2/2): версия плана-базиса; ЕДИНСТВЕННОЕ место базиса |

Констрейнты/индексы:

- `uq_declared_input_row_key (batch_id, period, request_period, direction_code,
  analytic_group_code)` — нет дублей полного ключа в версии;
- `ix_declared_input_row_key (period, request_period, direction_code,
  analytic_group_code, batch_id)` — access-path `current_value` и чтения по кортежу;
- `ix_declared_input_row_batch (batch_id)` — явный путь истории по версии (по образцу
  `ix_plan_output_fact_load_batch`).

## 3. `declared_input_audit` — аудит правки (свидетельство, переживает всё)

Одна запись = одна правка одной строки. Самодостаточен: кто/когда — снимком из версии,
старое — вычислено сервером `current_value` до вставки.

| Колонка | Тип | NULL | Комментарий |
|---|---|---|---|
| `id` | `_bigint_identity()` PK | нет | |
| `batch_id` | FK → `declared_input_batch.id` | нет | правка какой версии |
| `period`, `request_period`, `direction_code`, `analytic_group_code` | как у строки | нет | ПОЛНЫЙ ключ правки (снимок) |
| `old_mass_g` | `Numeric(18,3)` | ДА | NULL = правки не было (первая); NULL ≠ 0 |
| `new_mass_g` | `Numeric(18,3)` | нет | = строке |
| `external_ref` | `Unicode(400)` | нет | Р-7: ссылка на ВНЕШНЕЕ согласование (письмо/чат/документ) |
| `reverts_batch_id` | `_bigint_identity()` | ДА | откат: версия, чья правка возвращается; БЕЗ FK — аудит не тянет связей (паттерн `capture_purge_item`) |
| `loaded_at` | `_loaded_at_type()`, server_default | нет | снимок момента |
| `loaded_by` | `Unicode(255)` | нет | снимок автора |

Индексы: `ix_declared_input_audit_key (period, request_period, direction_code,
analytic_group_code, batch_id)`, `ix_declared_input_audit_batch (batch_id)`.

## 4. Доменные типы и константы (`src/app/declared_inputs/models.py`)

- `ORIGIN_MANUAL = 'manual'`, `ORIGIN_CALCULATED = 'calculated'`, `ORIGINS`;
- `STATUS_ACCEPTED = 'accepted'`; `LOADED_BY_MAX = 255`; `CLIENT_REF_MAX = 64`,
  `EXTERNAL_REF_MAX = 400`;
- парсеры тела (Pydantic в роутере — форма; домен — содержимое): масса (3 знака; знак —
  правило строки 030/П.2: корректировка `period == request_period` — любой знак
  (аддитивная дельта), перенос — строго `> 0` (итог-абсолют), 0 — отмена), периоды
  (первый день месяца), `origin`, `reverts_batch_id ≥ 1`;
- доменные ошибки: `DeclaredRejectedError` (→422), `DeclaredStaleBasisError` (→409,
  несёт свежие операнды), `DeclaredClientRefConflictError` (→409), `DeclaredNotFoundError`
  (→404).

## 5. Правила валидации write-пути (порядок = порядок отказов)

1. `client_ref` отсутствует/пустой/длиннее 64 — дефект ФОРМЫ (422 FastAPI-detail).
2. Идемпотентность: `client_ref` существует → вернуть версию (`created: false`); тело
   не разбирается. Существует, а тело отличается → 409 конфликт ключа.
3. Пустая пачка строк → 422 «версия без строк не несёт свидетельства».
4. Дубли полного ключа в пачке → 422.
5. Справочники: `direction_code`/`analytic_group_code` не существуют → 422.
6. Операнды: `capture_id`/`load_batch_id` не существуют или слепок скрыт → 422.
7. Stale: свежее зерно слепка / свежее версия оси базиса → 409 `stale_basis` + тело
   со свежими операндами.
8. Точность > 3 знаков, целых разрядов > 15, период не первым днём месяца, `origin` вне
   множества, минус или ноль у ПЕРЕНОСА (оси различны — итог-абсолют) → 422. Минус у
   корректировки (оси равны) валиден (030/П.2).
9. `reverts_batch_id` не существует → 422.

Отказ на любом шаге — БД-транзакция не начиналась либо откат: регистр нетронут
(тест «после отказа — ноль записей» по канону SC-002/017).

## 6. Состояния и жизненный цикл

- Версия: `accepted` → навсегда (append-only; удаления/ретенции регистра нет — вне
  границ Ш6.1).
- Строка: неизменяема; «правка» = новая строка в новой версии.
- Откат: новая версия со строками, возвращающими прежние абсолюты; связь —
  `reverts_batch_id` аудита.
- Действующее значение полного ключа: строка с max `batch_id`.

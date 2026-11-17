# Research — регистр объявленных входов, ядро (Phase 0)

**Фича**: 019-declared-inputs · **Дата**: 2026-11-17 · все решения — разведка кода репозитория
на базе `a0b4c63`; NEEDS CLARIFICATION в спеке нет, здесь — техника, а не предмет.

## 1. Идемпотентность: `client_ref` UNIQUE на заголовке версии

**Решение**: ключ отправки — обязательное поле тела `client_ref` (Unicode(64)); в таблице
заголовка UNIQUE. Повтор того же `client_ref` возвращает существующую версию (200,
`created: false`), тело повторно не разбирается (по образцу `publish_capture` →
`_resolve_existing`). Повтор того же `client_ref` с ДРУГИМ содержимым — `409` конфликт
ключа, не тихая замена (принцип III).

**Почему не fingerprint-пачки**: отпечаток содержимого различает «повтор» от «новая правка
того же смысла» НЕЛЬЗЯ — откат-повтор даёт то же содержимое при другой сделке. Единственный
естественный источник уникальности — клиент (сеанс сохранения UI), как Idempotency-Key.

**Альтернативы**: без ключа, «повтор = та же пачка байт» — отвергнуто (таймаут-повтор после
правки полей неразличим); UNIQUE на fingerprint — отвергнуто (ломает откат-повтор).

## 2. Stale-проверка операндов (409 stale_basis)

**Решение**: перед записью сервер проверяет обе присланные ссылки:

- **слепок**: `EXISTS (SELECT 1 FROM capture_batch c2 WHERE c2.grain = :grain AND
  c2.as_of > :as_of AND c2.rows_purged_at IS NULL)` — где `:grain/:as_of` — зерно и момент
  ПРИСЛАННОГО `capture_id`. Есть более свежее живое зерно той же гранулярности → 409, в теле —
  свежий слепок (`latest_capture_batches(grain=…, limit=1)`).
- **базис**: `EXISTS (SELECT 1 FROM load_batch l2 WHERE l2.param_year = :year AND
  l2.param_plan_kind = :kind AND l2.loaded_at > :loaded_at)` относительно присланного
  `load_batch.id`. Планы другой оси (годовой vs оперативный) stale не создают.

Присланный слепок скрыт (`rows_purged_at IS NOT NULL` у него самого) или не существует →
422 (мёртвый операнд), а не 409: это дефект содержимого, а не гонка свежести. Аналогично
несуществующий `load_batch.id`.

**Альтернативы**: «сверять с последним вообще» без зерна — отвергнуто: зерно будущей витрины
Э2-А неизвестно, зерно присланного слепка всегда известно.

## 3. Действующее значение кортежа и «старое значение» аудита

**Решение**: действующее значение по ПОЛНОМУ ключу (`period`, `request_period`,
`direction_code`, `analytic_group_code`) — строка с максимальным `batch_id` среди всех
версий (строки append-only, `batch_id` монотонен; тай-брейк не нужен — кортеж уникален
внутри версии). `old_mass_g` аудита вычисляется этим же чтением ДО вставки: одна функция
`current_value(session, full_key)` используется и write-путём (аудит), и read-путём (`current`)
— расхождение «аудит сказал одно, чтение другое» невозможно по построению (паттерн
retention: сухой и реальный прогон отбирают одним кодом).

Первая правка ключа: `old_mass_g = NULL` (семантика «правки не было», не 0 — NULL ≠ 0,
правило конституции для мер).

## 4. Схема: три таблицы, вторая ось, инварианты

**Решение** (`data-model.md` — полный DDL-уровень):

- `declared_input_batch` — заголовок по образцу `capture_batch`: `id`, `client_ref`
  (UNIQUE), `row_count`, `status` (`accepted`), `loaded_at` (`_loaded_at_type`,
  server_default), `loaded_by` (Unicode(255), из токена, обрезка по образцу writer).
- `declared_input_row` — `(batch_id, row_no)` PK по образцу `capture_row` (кластерность,
  детерминированный порядок чтения); полный ключ UNIQUE: `(batch_id, period, request_period,
  direction_code, analytic_group_code)`; FK: `batch_id` → batch, `direction_code` →
  `dict_plan_direction.code`, `analytic_group_code` → `dict_analytic_group.code`,
  `capture_id` → `capture_batch.capture_id`, `load_batch_id` → `load_batch.id`. Мера:
  `mass_g NUMERIC(18,3) NOT NULL CHECK (mass_g >= 0)`; `origin Unicode(10) NOT NULL CHECK
  (origin IN ('manual','calculated'))`; периоды `Date NOT NULL` (первый день месяца —
  валидация приёма, не CHECK: сообщение 422 осмысленнее констрейнта).
- `declared_input_audit` — аудит правки, самодостаточен (переживает всё): `id`, `batch_id`
  FK, ПОЛНЫЙ ключ правки, `old_mass_g NUMERIC(18,3) NULL`, `new_mass_g`, `external_ref`
  Unicode(400) NOT NULL, `reverts_batch_id` NULLable (без FK: аудит — свидетельство, связи
  со строками не тянет; паттерн `capture_purge_item.capture_id` без FK).

Индексы: PK покрывает чтение версии постранично; `ix_declared_input_row_key (period,
request_period, direction_code, analytic_group_code, batch_id)` — access-path для
`current_value` и чтения по кортежу; аудит — `ix_declared_input_audit_key` по полному ключу
и `ix_declared_input_audit_batch` по `batch_id`.

**Альтернативы**: единая таблица строк+аудита — отвергнута (Р-7 требует ссылку на согласование
у правки, аудит — отдельная сущность по брифу); колонка `pinned` — НЕ заводится (Р-6);
`old_value` у строки — отвергнуто (строка immutable, аудит — свидетельство перехода).

## 5. Миграция 0013: механика и диалекты

**Решение**: `0013_declared_inputs.py`, `down_revision = 0012_capture_balances_wh_type`.
Три `CREATE TABLE` + индексы; ветвления по диалекту НЕ требуется (create-таблица
кросс-диалектна; `NUMERIC`, `UNIQUE`, `CHECK` компилируются одинаково) — но литералы
CHECK (`origin`, `mass_g >= 0`) объявляются константами МОДУЛЯ миграции и сносятся в
модели тестом (грабля F8.3). `downgrade()` — DROP в обратном порядке С ЗАЩИТОЙ по канону
0011 `_assert_columns_empty`: если в регистре есть строки — RuntimeError ДО любых DDL
(откат при живых правках — решение владельца, не тихая потеря). Бэкфилла нет (регистр пуст).
Автотест: `upgrade → downgrade → upgrade` на чистой и предзаполненной БД + компиляция DDL
под `mssql.dialect()` + сведение литералов models↔миграция.

**ГРАБЛЯ 10635** (ONLINE=ON после UPDATE при LOB): не применяется — миграция только CREATE,
без UPDATE и перестроек индексов; вывод зафиксирован в докстринге по канону 0010/0011.

## 6. Write-путь: чистая сборка payload + транзакция

**Решение** (паттерн `capture/writer.py` дословно):

- `src/app/declared_inputs/__init__.py`, `models.py` (доменные типы/ошибки/парсеры),
  `writer.py` (`build_declared_payload` — ЧИСТАЯ, без БД и времени; `publish_declared` —
  транзакция: stale-проверки → вставка batch → flush → строки порцией → аудит → commit),
  `queries.py` (`current_value`, чтение версий/строк/аудита, пагинация по образцу
  `capture/queries.py`: limit/offset + count).
- Идемпотентность ДО stale-проверок и разбора тела (дешёвый повтор).
- Все отказы — доменные исключения → роутер переводит в 422/409; «регистр нетронут» —
  rollback + отсутствие flush-артефактов, тест по образцу SC-002 спеки 017.
- Golden: `build_declared_payload` + `payload_to_jsonable` (Decimal→str с сохранением
  масштаба, как у capture) → `tests/golden/declared_inputs_write_payload_*.json`.

## 7. Роутер и гард

**Решение**: `src/app/routers/declared_inputs.py`, включение в `app.main` по образцу
capture: `prefix=f"{API_PREFIX}/declared-inputs"`, `dependencies=[Depends(current_user)]`
(П5 — защищён по умолчанию), `RequiredUser` на write-эндпоинте. Тонкий адаптер: форма →
домен → HTTP-код.

## 8. Контракт: версия и бампы

**Решение**: новый ресурс — НОВЫЙ контракт `v1.0.0` (не MINOR к чужим: у declared-inputs
нет истории). Потребителей на бою нет; UI Э2 придёт первым и примет контракт целиком.
Ссылки Р-3 в `load_batch` НЕ добавляются (решение владельца 2026-11-17 по F18). Регистр
захвата и plan-output не меняются вовсе.

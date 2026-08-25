# Quickstart — приёмка F10 на боевом контуре

**Фича**: удаление версии планового регистра · [spec.md](./spec.md) · [contracts/plan-purge-endpoint.md](./contracts/plan-purge-endpoint.md)

Приёмку проводит **планирующий контур**. Роль оператора — подтвердить СПИСОК версий к удалению;
удаляет сервис, по одной версии за вызов.

> **Честная оговорка о тестах.** Тесты на SQLite воспроизводят **постусловия** (сколько строк
> осталось, что вернулось к предыдущей версии, целы ли метаданные, что в аудите) и **не
> воспроизводят механику MS SQL**: порционность под блокировками, поведение журнала транзакций,
> эскалацию блокировок. Всё, что относится к механике, проверяется только здесь. Пункты 5 и 9 — как
> раз про механику.

## 0. Перед началом: зафиксировать состояние

Номера версий на бою **сдвигаются** — оператор грузит планы руками. Ни один шаг ниже не зашивает
идентификатор: он берётся из запроса.

**0.1. Снимок числа строк по каждой версии** (эталон для сверки «остальные версии не тронуты»):

```sql
SELECT lb.id, lb.source_file, lb.param_plan_kind, lb.param_year, lb.as_of,
       lb.row_count AS declared_rows, lb.rows_purged_at,
       COUNT(f.id) AS actual_rows
FROM load_batch lb
LEFT JOIN plan_output_fact f ON f.load_batch_id = lb.id
GROUP BY lb.id, lb.source_file, lb.param_plan_kind, lb.param_year, lb.as_of,
         lb.row_count, lb.rows_purged_at
ORDER BY lb.id;
```

Сохранить результат в файл — он понадобится в п. 6 и 8.

**0.2. Снимок «текущего оперативного плана выпуска»** — контрольная цифра приёмки:

```sql
WITH ranked AS (
  SELECT f.*, ROW_NUMBER() OVER (
           PARTITION BY f.period, f.indicator_code, f.plan_kind_code,
                        f.direction_code, f.analytic_group_code, f.contract_type_code
           ORDER BY lb.loaded_at DESC, lb.id DESC) AS rn
  FROM plan_output_fact f
  JOIN load_batch lb ON lb.id = f.load_batch_id
)
SELECT COUNT(*) AS rows_in_plan, SUM(mass_g) AS total_mass_g
FROM ranked
WHERE rn = 1 AND indicator_code = N'План выпуска' AND plan_kind_code = N'Оперативный';
```

Ожидаемое **до** удаления (замер 2026-08-24): `29` строк, `736461.29`.
Ожидаемое **после** удаления версии-проверки шаблона: `24` строки, `553244.28`.

Запрос — дословно правило чтения из `docs/consumer-guide.md` §3. Если он даёт другие числа, значит
оператор уже что-то догрузил: пересчитать ожидание по сухим прогонам (п. 3), а не подгонять.

## 1. Миграция

```bash
docker compose -f docker-compose.dev.yml --profile migrate run --rm migrate
```

Проверить, что появилось:

```sql
SELECT name FROM sys.columns WHERE object_id = OBJECT_ID('load_batch') AND name = 'rows_purged_at';
SELECT name FROM sys.tables WHERE name = 'plan_batch_purge';
SELECT fk.name, c.name AS column_name
FROM sys.foreign_keys fk
JOIN sys.foreign_key_columns fkc ON fkc.constraint_object_id = fk.object_id
JOIN sys.columns c ON c.object_id = fkc.parent_object_id AND c.column_id = fkc.parent_column_id
WHERE fk.parent_object_id = OBJECT_ID('plan_batch_purge');
```

Ожидается: колонка есть и у всех существующих версий `NULL`; таблица есть; **FK на `load_batch`
есть** (в отличие от аудита захвата — см. data-model §3). Число строк регистра миграцией не
изменилось: перепроверить п. 0.1 — все `actual_rows` те же.

## 2. Список кандидатов к удалению

Версии, которые оператор называл тестовыми, находятся по журналу — глазами, не маской:

```sql
SELECT id, loaded_at, loaded_by, source_file, param_year, param_plan_kind, as_of, row_count
FROM load_batch
ORDER BY id;
```

Список согласовать с оператором **до** любого вызова с `confirm=true`. Массового удаления в сервисе
нет по построению: одна версия за вызов.

## 3. Сухие прогоны (ничего не удаляют)

Для каждой версии из согласованного списка:

```bash
curl -sS -X DELETE "$BASE/plan-output/batches/$ID" -H "Authorization: Bearer $TOKEN" | jq .
```

`confirm` не передаётся вовсе — это и есть проверка FR-002: **забытый параметр даёт предпросмотр**.

Что смотреть в ответе:

- `mode = "dry"`, `rows_deleted = 0`;
- `impact.rows_total` совпадает с `actual_rows` из п. 0.1;
- **две ситуации обязаны различаться**:
  - версия-негативный кейс приёмки (файл 2026 года, загруженный с `year=2027`):
    `rows_in_current_plan = rows_total`, `tuples_disappearing = rows_total`,
    `tuples_reverting = 0`, `rows_shadowed = 0` — кортежей за этот год больше нигде нет;
  - версия-проверка шаблона: `rows_in_current_plan` **меньше** `rows_total`
    (ожидание по замеру: 5 из 15), `tuples_disappearing = 5`, `tuples_reverting = 0`,
    `rows_shadowed = 10` — десять строк перекрыты более новой версией, их удаление потребителю
    не видно;
- `batch.rows_purged_at = null`.

Затем проверить, что сухой прогон действительно ничего не сделал: п. 0.1 и п. 0.2 дают те же числа,
что до вызова.

**Проверить неподтверждающее значение** (второй способ забыть параметр):

```bash
curl -sS -X DELETE "$BASE/plan-output/batches/$ID?confirm=1" -H "Authorization: Bearer $TOKEN" | jq .mode
```

Ожидается `"dry"` либо `422` — **не** `"real"`.

**Проверить сумму:** сложить `tuples_disappearing` по всем версиям списка — столько строк должно
уйти из текущего плана. Для оперативного плана выпуска это должно дать разницу 29 → 24.

## 4. Аудит сухих прогонов

```sql
SELECT purge_id, load_batch_id, mode, requested_by, started_at, finished_at,
       rows_total, rows_in_current_plan, tuples_reverting, tuples_disappearing,
       rows_deleted, resumed
FROM plan_batch_purge
ORDER BY purge_id;
```

Ожидается: по одной строке на каждый сухой прогон, `mode = 'dry'`, `rows_deleted = 0`,
`requested_by` — почта из токена (не из тела запроса), `finished_at` заполнен.

## 5. Реальное удаление (механика — только здесь)

По одной версии, по согласованному списку:

```bash
curl -sS -X DELETE "$BASE/plan-output/batches/$ID?confirm=true" -H "Authorization: Bearer $TOKEN" | jq .
```

Ожидается: `mode = "real"`, `rows_deleted` = `impact.rows_total` из сухого прогона,
`batch.rows_purged_at` заполнен, `resumed = false`.

**Проверка порционности на настоящей БД** — версии малы, поэтому порционность видна только при
маленькой порции. На ОДНОЙ версии из списка задать порцию явно:

```bash
curl -sS -X DELETE "$BASE/plan-output/batches/$ID?confirm=true&chunk_rows=100" \
  -H "Authorization: Bearer $TOKEN" | jq '.chunk_rows, .rows_deleted'
```

Ожидается: `chunk_rows = 100`, `rows_deleted` — полное число строк версии. В журнале
`plan_batch_purge.chunk_rows = 100` (применённое значение хранится значением, не ссылкой на
настройку). Это и есть проверка того, что порционность не зависит от размера данных: версия удалена
целиком, число запросов определил код.

## 6. Постусловия удаления

**6.1. Строк версии нет, метаданные целы:**

```sql
SELECT lb.id, lb.source_file, lb.param_year, lb.param_plan_kind, lb.as_of,
       lb.row_count, lb.status, lb.capture_id, lb.rows_purged_at,
       (SELECT COUNT(*) FROM plan_output_fact f WHERE f.load_batch_id = lb.id) AS actual_rows
FROM load_batch lb WHERE lb.id = $ID;
```

Ожидается: запись **есть**; `actual_rows = 0`; `rows_purged_at` заполнен; `row_count` — прежнее
объявленное число (**не ноль**: это два разных факта); `source_file`, `param_year`,
`param_plan_kind`, `as_of`, `status`, `capture_id` совпадают со снимком п. 0.1.

**6.2. Остальные версии не тронуты:** повторить п. 0.1 и сверить `actual_rows` по каждой не
удалённой версии с эталоном — все до одной должны совпасть.

**6.3. Регистр захвата не тронут** (Р6):

```sql
SELECT cb.capture_id, cb.as_of, cb.grain, cb.status, cb.rows_purged_at,
       (SELECT COUNT(*) FROM capture_row r WHERE r.capture_id = cb.capture_id) AS rows_now
FROM capture_batch cb ORDER BY cb.capture_id;
```

Сверить со снимком, сделанным до приёмки: ни числа строк, ни статусы, ни `rows_purged_at` не
изменились.

**6.4. Контрольная цифра:** повторить п. 0.2 → **24 строки, Σ массы 553 244,28**. Это главный
критерий приёмки; расхождение здесь означает, что расчёт последствий и фактическое удаление
разошлись, — блокирующий дефект.

## 7. Повторное удаление и несуществующая версия

```bash
curl -sS -o /dev/null -w '%{http_code}\n' -X DELETE \
  "$BASE/plan-output/batches/$ID?confirm=true" -H "Authorization: Bearer $TOKEN"   # уже очищена
curl -sS -o /dev/null -w '%{http_code}\n' -X DELETE \
  "$BASE/plan-output/batches/$ID" -H "Authorization: Bearer $TOKEN"                # сухой по очищенной
curl -sS -o /dev/null -w '%{http_code}\n' -X DELETE \
  "$BASE/plan-output/batches/999999" -H "Authorization: Bearer $TOKEN"             # нет такой
```

Ожидается `409`, `409`, `404`. И главное — **в `plan_batch_purge` не появилось новых строк** после
этих трёх вызовов: прогона не было, списывать нечего.

Ещё два отказа, добавленные по результатам гейтов:

```bash
# Порция больше настройки сервиса — снимает защиту от эскалации блокировок
curl -sS -o /dev/null -w '%{http_code}\n' -X DELETE \
  "$BASE/plan-output/batches/$ID?confirm=true&chunk_rows=1000000" -H "Authorization: Bearer $TOKEN"

# Сверка очищенной версии: сравнивать файл не с чем
curl -sS -o /dev/null -w '%{http_code}\n' -X POST "$BASE/plan-output/reconcile" \
  -H "Authorization: Bearer $TOKEN" -F "file=@plan.xlsx" -F "load_batch_id=$PURGED"
```

Ожидается `422` и `409`. Второй отказ важен по существу: до него сверка очищенной версии выдавала
правдоподобный отчёт о расхождениях, и оператор искал бы рассинхрон данных там, где его нет.

## 8. Чтение очищенной версии

```bash
curl -sS "$BASE/plan-output/batches?limit=3" -H "Authorization: Bearer $TOKEN" | jq '.batches[] | {id, rows_purged_at}'
curl -sS "$BASE/plan-output/batches/rows?batch_ids=$PURGED,$INTACT&limit=5" -H "Authorization: Bearer $TOKEN" \
  | jq '{total, purged_batch_ids, first: .items[0].load_batch_id}'
curl -sS "$BASE/plan-output/batches/export?batch_ids=$PURGED,$INTACT" -H "Authorization: Bearer $TOKEN" -o /tmp/f10.xlsx
```

Ожидается:

- в сводке очищенная версия **присутствует** и несёт `rows_purged_at`;
- в строках: `purged_batch_ids` содержит очищенную версию, `total` и `items` — только строки целой
  версии, **отказа нет**;
- в файле: основной лист — строки целой версии; есть лист **«Очищенные версии»** с перечислением.

В интерфейсе на странице «Планы» у очищенной версии виден бейдж **«строки удалены»**.

## 9. Прерванный прогон (проверять только при возможности, не блокирующий пункт)

Сценарий существует ради состояния «отметка стоит, строки остались». Воспроизвести на бою намеренно
нельзя без риска, поэтому пункт **необязательный**; на SQLite он закрыт тестом. Если состояние
возникло само (процесс умер), признак таков:

```sql
SELECT lb.id, lb.rows_purged_at,
       (SELECT COUNT(*) FROM plan_output_fact f WHERE f.load_batch_id = lb.id) AS rows_left
FROM load_batch lb WHERE lb.rows_purged_at IS NOT NULL;
SELECT purge_id, load_batch_id, mode, finished_at FROM plan_batch_purge WHERE finished_at IS NULL;
```

`rows_left > 0` при заполненном `rows_purged_at` и/или незакрытый `finished_at` — прерванный прогон.

Лечение — вызов с ДВУМЯ флагами:

```bash
curl -sS -X DELETE "$BASE/plan-output/batches/$ID?confirm=true&resume=true" \
  -H "Authorization: Bearer $TOKEN" | jq '.resumed, .rows_deleted'
```

Ожидается `resumed: true` и число дочищенных строк. **Без `resume=true` тот же вызов даёт `409`** —
и это правильно: «прогон прерван» и «прогон идёт прямо сейчас» снаружи неотличимы, поэтому дочистка
требует утверждения человека, а не догадки сервиса. Прежде чем передавать `resume`, убедитесь, что
прогон действительно не идёт (в журнале нет записи с пустым `finished_at`, созданной минуту назад).

## 10. Уведомление потребителей — условие сдачи, а не опрятность

`docs/consumer-guide.md` обязан быть обновлён **до первого удаления на бою** (FR-020, принцип I
v1.2.1): что версия может быть очищена, что означает `rows_purged_at`, что правило «текущий план =
`max(loaded_at)`» **не меняется** и запросы править не нужно, и что промежуточное состояние
порционного удаления наблюдаемо как префикс конечного.

## Итог приёмки

Пройдено, если: сухие прогоны различают «исчезнет» и «вернётся к предыдущей версии» и ничего не
меняют; реальное удаление даёт **24 строки и Σ массы 553 244,28** в текущем оперативном плане
выпуска; метаданные всех версий целы; остальные версии и регистр захвата не тронуты; повтор и
несуществующая версия дают понятные отказы без записи в аудит; очищенная версия читается как
очищенная, а не как пустая; инструкция потребителя обновлена.

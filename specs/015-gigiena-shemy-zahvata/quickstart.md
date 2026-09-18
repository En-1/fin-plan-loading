# Quickstart: проверка гигиены схемы регистра захвата

## Автоматические проверки (эта фича, venv, без Docker)

```bash
python -m pytest -q
python -m ruff check src tests
```

Ожидаемое число зелёных тестов фиксируется в `tasks.md`, заморозке `docs/handoff/015-freeze.md` и
вердиктах гейтов — **одним числом**, с составом (`было N + новых M`). Skip, если появится, называется
поимённо (какой тест, при каком условии, что значит его появление).

Обратный переход схемы проверяется тем же прогоном (`test_migration_0009_capture_hygiene.py`,
`upgrade → downgrade → upgrade`), автоматически.

## Локальный прогон миграции (SQLite, для разработки — не доказывает поведение MS SQL)

```bash
DATABASE_URL="sqlite:///$(pwd)/tmp_capture_hygiene.db" python -m alembic upgrade head
DATABASE_URL="sqlite:///$(pwd)/tmp_capture_hygiene.db" python -m alembic downgrade -1
DATABASE_URL="sqlite:///$(pwd)/tmp_capture_hygiene.db" python -m alembic upgrade head
```

## Приёмка на бою (выполняет ПЛАНИРУЮЩИЙ контур после деплоя, read-only канал `mssql`)

Эта фича не даёт этому окну писать в боевую БД (нет токена записи, Docker недоступен) — три проверки
из readiness-критериев мандата подтверждаются read-only каналом ПОСЛЕ того, как `migrate`-контейнер
применит ревизию:

**1. Сжатие — все индексы обеих таблиц:**

```sql
SELECT t.name AS table_name, i.name AS index_name, i.type_desc, p.data_compression_desc
FROM sys.indexes i
JOIN sys.partitions p ON p.object_id = i.object_id AND p.index_id = i.index_id
JOIN sys.tables t ON t.object_id = i.object_id
WHERE t.name IN ('capture_batch', 'capture_row')
ORDER BY t.name, i.index_id;
```

Ожидание: `data_compression_desc = 'PAGE'` у каждой строки без исключения.

**2. Бэкфилл — число строк не изменилось, признак заполнен у всех:**

```sql
SELECT COUNT(*) AS total_rows,
       SUM(CASE WHEN grain IS NULL THEN 1 ELSE 0 END) AS unfilled
FROM capture_row;
```

Ожидание: `unfilled = 0`; `total_rows` — то же число, что было до миграции (сверяется со снимком
«до», который планирующий контур снимает перед запуском `migrate`).

**3. Инвариант держится на боевых данных обеих гранулярностей:**

```sql
SELECT cb.grain,
       COUNT(*) AS rows_total,
       SUM(CASE WHEN cr.grain <> cb.grain THEN 1 ELSE 0 END) AS mismatched_grain
FROM capture_row cr
JOIN capture_batch cb ON cb.capture_id = cr.capture_id
GROUP BY cb.grain;
```

Ожидание: `mismatched_grain = 0` в обеих строках (иначе `CHECK` не позволил бы миграции завершиться —
это подтверждающий, а не решающий запрос).

## Первая публикация после релиза (проверяет писателя, не миграцию)

Первая же публикация захвата любой гранулярности после деплоя — фактическая проверка, что
`app.capture.writer.publish_capture` заполняет `grain` у новых строк (иначе `NOT NULL`/`CHECK` отклонят
вставку). Автоматический golden-master-тест (`tests/unit/test_capture_payload.py`) покрывает это до
деплоя; на бою — первая штатная загрузка ФинПлана подтверждает то же на реальных данных.

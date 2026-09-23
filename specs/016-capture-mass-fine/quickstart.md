# Quickstart: проверка меры «масса в чистоте» в регистре захвата

## Автоматические проверки (эта фича, venv, без Docker)

```bash
python -m pytest -q
python -m ruff check src tests
```

Ожидаемое число зелёных тестов фиксируется в `tasks.md`, заморозке `docs/handoff/016-freeze.md` и
вердиктах гейтов — **одним числом**, с составом (`было N + новых M`). Skip, если появится, называется
поимённо.

Обратный переход схемы проверяется тем же прогоном (`test_migration_0010_capture_mass_fine.py`,
`upgrade → downgrade → upgrade`), автоматически.

## Локальный прогон миграции (SQLite, для разработки — не доказывает поведение MS SQL)

```bash
DATABASE_URL="sqlite:///$(pwd)/tmp_capture_mass_fine.db" python -m alembic upgrade head
DATABASE_URL="sqlite:///$(pwd)/tmp_capture_mass_fine.db" python -m alembic downgrade -1
DATABASE_URL="sqlite:///$(pwd)/tmp_capture_mass_fine.db" python -m alembic upgrade head
```

Эта миграция — только `ADD COLUMN NULL` (research.md §7): SQLite воспроизводит саму механику полно
(в отличие от F8.3, где сжатие и `WITH CHECK` не воспроизводились). Единственное, чего локальный
прогон не проверяет, — что `ALTER TABLE ADD COLUMN` на MS SQL Enterprise остаётся метаданной
операцией без блокировки таблицы (research.md §7); это подтверждается приёмкой.

## Ручная проверка обратной совместимости (до деплоя, без БД)

Проверить, что старый golden-payload (без `mass_fine_g`, `tests/golden/capture_write_payload_*.json`,
форма ДО этой фичи) по-прежнему проходит `build_capture_payload`/`publish_capture` без единой правки
самого файла — это и есть FR-007 в исполнении, до похода в БД:

```bash
python -m pytest tests/test_capture_load.py -k legacy -q
```

(имя теста — по факту реализации в `tasks.md`; критерий — тот же golden-файл, что был до фичи, не
регенерированный, а использованный как есть).

## Приёмка на бою (выполняет ПЛАНИРУЮЩИЙ контур после деплоя, read-only канал `mssql`)

**1. Существующие данные не тронуты:**

```sql
SELECT COUNT(*) AS total_rows,
       SUM(CASE WHEN mass_fine_g IS NOT NULL THEN 1 ELSE 0 END) AS with_mass_fine
FROM capture_row;

SELECT capture_id, checksum_mass_fine_g
FROM capture_batch
WHERE capture_id IN (35, 36);  -- существующие боевые версии на дату ADR-0006; пересчитать capture_id
                                -- заново, если к моменту приёмки список изменился
```

Ожидание: `total_rows` — то же число, что было до миграции; `with_mass_fine = 0` до первой публикации
ФинПлана с расширенным заголовком; `checksum_mass_fine_g` у версий 35/36 — `NULL`.

**2. Первая публикация с расширенным заголовком принята и посчитана:**

```sql
SELECT TOP 5 capture_id, as_of, grain, checksum_mass_fine_g
FROM capture_batch
ORDER BY capture_id DESC;
```

Ожидание: у версий, опубликованных после релиза, `checksum_mass_fine_g` — число (в т.ч. `0`, если
ФинПлан ещё не начал заполнять величину построчно, но уже перешёл на расширенный заголовок), не
`NULL`.

**3. Удаление версии с заполненной мерой переносит контрольную сумму в аудит:**

```sql
SELECT run_id, capture_id, checksum_mass_fine_g
FROM capture_purge_item
WHERE capture_id = :capture_id_с_мерой;  -- версия, удалённая ПОСЛЕ первой публикации с мерой
```

Ожидание: значение совпадает с тем, что было в `capture_batch.checksum_mass_fine_g` непосредственно
перед удалением (сверяется со снимком, который планирующий контур обязан снять до прогона ретенции).

## Что НЕ проверяется этой приёмкой

Содержательная корректность самого числа (совпадает ли `mass_fine_g` с реальной пробой номенклатуры
в 1С) — вне зоны ответственности сервиса (ADR-0006: считает ФинПлан, сервис хранит и суммирует).

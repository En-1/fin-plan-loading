# Заморозка 021 — Ш6.2: пиннинг-доп ретенции от declared_input + balances_limit

БАЗА: a0aceaf
ФАЗА: реализация (гейты `verify + review` запускает планирующий чат)
SHA РЕАЛИЗАЦИИ: c7eba63 (feat-коммит кода+тестов; диф гейтов `a0aceaf..c7eba63`, в него
попадает и коммит брифа `5c68d71` — это нормально, бриф так предписывает).
Ветка: main форка origin, запушено.

## СДЕЛАНО

- **REQ-1** `pinned_references` (`src/app/capture/retention.py`) учитывает второй источник:
  строки `declared_input_row` → DISTINCT пары `(capture_id, batch_id)`; закрепитель =
  `declared_input_batch.id`. Фильтр статусов не заводился (статус один `accepted`).
  Конвейер (`_with_pinning`, `plan_for_grain` skip, отчёт `pinned_refs`, 409-цепочка,
  журнал `purge._item_values`) переиспользован без дублирования — второй реализации
  правила нет.
- **REQ-2** пиннится ЛЮБАЯ строка регистра без фильтра «действующая» (договорённость 2):
  регресс-тест — две правки одного ключа от разных слепков, закреплены оба.
- **REQ-3** `capture_purge_run.balances_limit` (nullable, `Integer`) в модели
  (`src/db/models.py`), пишется в `_open_run` из `plan.balances_limit`
  (`src/app/capture/purge.py`); `delete_version`-прогон — NULL; бэкфилла нет; роутер и
  `PurgeOutcome` не тронуты (лимит уже несли), точка чтения журнала через API не заводилась.
- **REQ-4** миграция `0014_purge_run_balances_limit` (первоначальный id был длиннее — см. «ГРАБЛИ — волна после PASS»): ADD COLUMN nullable,
  обратимая, guard отката ДО DDL при живых значениях (канон 0011/0013), литералы
  `TABLE_NAME`/`COLUMN_NAME` сверены с моделью тестом (тройная сверка состав/тип/nullable
  + компиляция типа под `mssql.dialect()`).

## НЕ СДЕЛАНО (вне мандата, как и заявлено брифом)

- SF-1/SF-2 бэклога, ретенция самого регистра declared_input, API чтения журнала,
  калибровка лимитов, Ш6.1/F18-предметы, UI — не тронуты.
- Golden `tests/golden/capture_purge_plan.json` НЕ обновлялся: правило `plan_for_grain`
  и поля `CaptureVersionSnapshot` не изменились (`pinned_refs` был в эталоне со времён
  F8.2), новых полей у снапшотов нет — обновлять нечего, подгонка не потребовалась.
- `config.py` (лимит balances) не менялся.

## ТЕСТЫ

`.venv\Scripts\python.exe -m pytest -q -m "not slow"` → **871 passed / 0 skipped,
11 deselected** (маркер slow, состав неизменен с 019: test_capture_load_volume ×7,
test_capture_purge_volume ×4).
`ruff check src tests migrations` → All checks passed.
SKIP: скипов нет.

## СОСТАВ ЧИСЛА

860 базы (заморозка 020) + 11 новых = 871:

- `tests/test_capture_retention.py` — 2:
  - `test_declared_input_pins_version_beyond_limit` (REQ-1: слепок declared-строки
    переживает ретенцию за лимитом, skip_reason=pinned, pinned_refs=1, ссылка в отчёте);
  - `test_superseded_declared_input_still_pins_its_snapshot` (REQ-2: историческая правка
    тоже закрепляет свой слепок; закреплены оба, versions_skipped=2).
- `tests/test_capture_purge_delete.py` — 2:
  - `test_declared_input_pinned_version_cannot_be_deleted` (ОВ2: 409 от нового источника
    по существующей цепочке, detail.load_batch_ids == id партии правки, прогонов 0);
  - `test_delete_version_run_carries_null_limits` (REQ-3: у delete_version все три лимита
    NULL, включая balances).
- `tests/test_migration_0014_purge_run_balances_limit.py` — 7:
  - follows_0013; upgrade_adds_nullable_int_column; upgrade_keeps_existing_runs_filling_null
    (NULL ≠ 0, бэкфилла нет); upgrade_downgrade_upgrade_cycle;
    downgrade_refuses_before_ddl_when_rule_was_applied (guard, схема остаётся накатанной);
    downgrade_drops_column_when_no_rule_recorded; column_literals_match_the_models
    (состав/тип/nullable + компиляция INTEGER под mssql).

Существующие скорректированы (не новые): `test_run_records_applied_rule_by_value`
(+balances_limit=4 в теле и сверке), `test_run_with_nothing_to_delete_is_still_recorded`
(+дефолтный balances_limit=6 из настроек), `test_migration_0005_purge.py::
test_migration_and_models_describe_the_same_journal` (исключение `balances_limit` в
`added_after_0005` — канон `added_after_0004`, см. ГРАБЛИ).

## СОСТАВ КОММИТА

`src/app/capture/{retention,models,purge}.py`, `src/db/models.py`,
`migrations/versions/0014_purge_run_balances_limit.py`,
`tests/fixtures_capture.py` (+`pin_by_declared_input`), `tests/test_capture_retention.py`,
`tests/test_capture_purge_delete.py`, `tests/test_capture_purge_audit.py`,
`tests/test_migration_0014_purge_run_balances_limit.py`,
`tests/test_migration_0005_purge.py` — коммит `c7eba63` (`feat(021)`).
Заморозка — отдельный `docs(021)`-коммит.

## ГРАБЛИ (встреченные в этом окне)

- Сверка журнала с моделями ЦЕЛИКОМ (`test_migration_0005`) краснеет от каждой новой
  колонки — расширено `added_after_0005` по канону `added_after_0004` (дисциплина
  исключений, не выключение теста).
- `SYSDATETIME()` как server_default на SQLite — неизвестная функция: INSERT прогона в
  миграционном тесте задаёт `started_at` явно (грабля F2, канон 0004).
- Компиляция `sa.Integer()` под `mssql.dialect()` — `INTEGER` (синоним INT в T-SQL),
  а не `INT`: ожидание в тесте сверено с фактической компиляцией.
- Инструмент правки при вставке «перед якорем» съел сигнатуру `registry_snapshot`
  (поймано первым же прогоном тестов, восстановлено) — длинные вставки по якорю
  перепроверять статусом-прогоном.

## Решения открытых вопросов

1. **Представление закрепителя из declared_input:** принята рекомендация —
   `declared_input_batch.id` в том же кортеже `pinned_refs` (int) без поля «источник»;
   потребителей два (`len()` в отчёте/журнале, печать id в 409) — оба источник не читают.
   Поле `CapturePinnedError.load_batch_ids` НЕ переименовывалось: имя — часть
   HTTP-контракта 409, переименование ломающее; в него кладётся смешанный кортеж.
2. **Отдельный тест 409 от нового источника:** да, добавлен
   (`test_declared_input_pinned_version_cannot_be_deleted`) — цепочка общая, источник новый.

## Осознанные отступления

- Текст 409-сообщения уточнён: «на неё ссылаются загрузки плана и/или версии регистра
  входов №…» вместо «загрузки плана №…». Причина: буквальное «цепочка без изменений»
  оставило бы фактически ЛОЖНЫЙ текст (id партий правки названы загрузками плана, их
  нельзя найти в `load_batch`). Машиночитаемая структура ответа (`error`, `capture_id`,
  `load_batch_ids`) и код 409 не изменены; договорённость 3 («не строить параллельный
  механизм») соблюдена — правка только строки сообщения. Рекомендация ОВ1 («оператору
  достаточно "закреплён версией входа №N"») прямо допускает этот текст.

## Расхождения бриф↔код

Не найдено. Адреса карты разведки подтвердились; `plan_retention` уже нёс
`balances_limit` в `PurgePlan` (F17), поэтому правка потока свелась к `_open_run` и модели.

## Для гейтов

- `[Δ]`-малое: миграция 0014 + запись в БД + поведение ретенции → `verify + review` оба.
- Мутационное зондирование/adversarial — задачи реализации из tasks.md 019 не для этого
  окна (в брифе 021 их нет).

## ГРАБЛИ — волна после PASS (деплой-отказ 18.11.2026)

**Факт.** Живой деплой миграции 0014 упал: revision id
`0014_capture_purge_run_balances_limit` (38 симв.) длиннее боевой колонки
`alembic_version.version_num` VARCHAR(32) — MS SQL ошибка 2628 (усечение) на
UPDATE версии, транзакция миграции откатилась целиком. Контур остался на
`0013_declared_inputs`, колонки `balances_limit` в `capture_purge_run` в бою нет
(проверено запросом). SQLite длину VARCHAR не форсирует — потому юнит-тесты были
зелёными и оба гейта дали PASS круг 1 (код `c7eba63`): дефект класса «длина
идентификатора», на встраиваемой БД невидимый.

**Состав волны (правка после PASS; перезапуск гейтов — за планирующим чатом):**

1. Миграция 0014: revision id `0014_capture_purge_run_balances_limit` →
   `0014_purge_run_balances_limit` (29 симв. ≤ 32), файл переименован
   соответственно (id = имя файла, стиль проекта); `down_revision` не тронут
   (`0013_declared_inputs`); других ссылок на старое имя в коде нет (поиск по
   репо; упоминания в вердиктах `docs/gates/021-*.md` — история на SHA `c7eba63`,
   не правились).
2. `tests/test_migration_0014_purge_run_balances_limit.py` — загрузчик `_load`
   переведён на новое имя файла (строка 43); имя файла теста не менялось.
3. Регресс-тест класса `test_all_revision_ids_fit_alembic_version_column`: все
   `revision` и `down_revision` во всех файлах `migrations/versions/*.py` ≤ 32
   симв. (граница боевой `version_num`), assert называет файл-нарушитель.

**Число зелёных после волны:** 872 = 871 (база, см. «Состав числа» выше) + 1
новый тест длины; 11 deselected — прежние slow (окно 019), 0 skipped.
`ruff check src tests migrations` — чисто.

**SHA волны:** d142043 (`fix(021)`; диф волны `c7eba63..d142043` — только миграция 0014
и её тесты).

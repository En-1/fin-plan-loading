# Вердикт гейта - окно `029` <F20 - зерно sales (факт продаж соседей) в регистр захвата>

## Шаг 1 - идентификация прогона

verdict: **PASS**
commit: `22c3959` (продуктовый SHA инкремента; прогон - с рабочего дерева, HEAD ушёл
вперёд продуктового только docs `f0526b1`: `git diff 22c3959..f0526b1` - вердикт verify,
`src/` не затронут, числа переносимы на `22c3959`)
base: `953ec81`
Предыдущий гейт: `f0526b1` - **`verify`** (PASS, prior gate; rerun не назначался)
gate: `/speckit-review` → code-reviewer (ревью свежим взглядом), **второй** прогон, без
перенастройки (rerun не потребовался)
run: `2026-12-02`, диапазон - инкремент `953ec81..HEAD` (продукт: `909b753` - feat
Ш.1-Ш.7/Ш.9, `22c3959` - docs Ш.8 контракт v1.4.0)
Код за пределами: `2c7776e` (канон-роллаут README агентов, вне продукта), `949246b`
(docs-поправка версии контракта v1.7.0→v1.4.0, ловля ошибки документации), `25f84eb` +
`f0526b1` (замер/вердикт verify) - docs-only, вне кода, review не покрывал (вне предмета)
suite: `1016 passed / 0 failed / 0 errors / 0 skipped` - команда
`.venv/Scripts/python -m pytest -q` (571.43 с; `11 deselected` - помеченные slow,
объёмные загрузки, состав как у 024-027); `.venv/Scripts/python -m ruff check src tests`
- All checks passed

Числа совпали с заморозкой `docs/handoff/029-freeze.md` и вердиктом verify дословно:
1016 = 944 (база 027) + 72. `skip` - 0; `deselect` - 11 slow, отдельная команда
`pytest -m slow`, состав не менялся.

### Ограничения подтверждения

- Тестовая база интеграции - in-memory SQLite, не MS SQL («SQLite не воспроизводит MS
  SQL»): DDL миграции 0017 проверены компиляцией под `mssql.dialect()` (17 тестов
  миграции, включая `test_check_condition_compiles_under_mssql_dialect` /
  `test_replacement_ddl_compiles_under_mssql_dialect` /
  `test_new_column_ddl_compiles_under_mssql_dialect`); прогон на MS SQL - человек
  (runbooks). Не проверялось на живом MS SQL, снижение не критично.
- Ретенция `sales`: сверка (модель, лимит) пройдена на обеих ветках тестов, но
  прямое взаимодействие sales/balances в одном retention-прогоне не тестировалось
  (см. nit N3 ниже). Отмечено как ограничение, не FAIL.
- Ревью-гейт: из числа мер добровольных исключены самостоятельные фиксы (гейт не
  правит код по определению) - находки зафиксированы здесь, правки - волна
  исполнителя при FAIL, пачка - в backlog при PASS.

## must_fix

Не найдено. Код продукта (`909b753`) по предмету инкремента соответствует брифу,
контракту v1.4.0 и принципам конституции.

## deferred

Выходящее за причины, зафиксированное для переноса (см. should_fix/nit - все под
перенос пачкой в `docs/backlog.md` планирующим окном):

- N1 (регресс-чувствительность `store_good_overrides` на соседнем словаре
  `analytic_groups`) - красное всплывёт при следующем словарном изменении, не сейчас;
  перенос в backlog, работа при следующей словарной декомпозиции.
- N2/N3 (полнота тестов полей и сценариев) - усиление, не дефект: существенные пути
  (K1-K6, сверка Σ, ретенция, миграция) покрыты; пробелы не влияют на приём.

## Глубинные вердикты по событиям

| Признак | Итог | Что подтверждено |
|---|---|---|
| F.2 знак мер только sales (REQ-2) | PASS | `MEASURES_MAY_BE_NEGATIVE_BY_GRAIN` - по зерну (csv_reader.py:176-181, `self._negative_ok` :292); у `summary`/`detail`/`balances` неотрицательность сохранена - тесты-регрессы `test_negative_measures_stay_rejected_for_other_grains` (unit :711) и `test_sales_negative_measures_stay_rejected_for_other_grains` (load :1274, 422 у summary). Расширение предела на отрицательную сторону (`parsed < -MEASURE_MAX`, :604) - граница полная |
| F.3 NULL-семантика cost_rub (REQ-3) | PASS | пустая ячейка → NULL (`_parse_cost_rub`, csv_reader.py:627+); NULL-строки вне Σ (`_read_row`, :469-474, вход только при не-None); NULL ≠ 0; мета (`source_diagnostics` с `null_rub_rows`) хранится как прислана без валидации - K2-тест дословной строки. Отдельная шкала 18,2 (COST_RUB_SCALE/MAX :255-258) не смешана с трёхзначной `MEASURE_SCALE` |
| F.7 day=1 только sales (REQ-7) | PASS | фильтр внутри `sales`-ветки `_parse_value` (:504-510); прочие зерна - день любой; тесты `test_other_grains_keep_any_day_of_month` (unit :734) и 422-ветка sales |
| F.4 миграция 0017 (REQ-4) | PASS | имя `0017_capture_sales` (18 симв.) - тест `test_revision_id_fits_alembic_version_column`; `down_revision = 0016_plan_version` - тест `test_0017_follows_0016`; литерал CHECK дословно синхронен `db/models.py:772-798` - тест `test_check_literal_matches_models` (двойная сверка; грабля F8.3); `sales_limit` в журнале; откат с защитой от тихой потери (`_assert_no_sales_data` до DDL - принцип III); ветвление диалектов по канону 0011/0012 |
| F.6 ретенция sales_limit=4 (REQ-6) | PASS | настройка `capture_retention_sales_limit: 4` (config.py:46-50); пара `(GRAIN_SALES, sales_limit)` в `plan_retention` (:310-317); `PurgeRun.sales_limit` в журнал (`purge.py:133`); StrictInt-параметр роутера (capture.py:334); golden `plan_for_grain` не тронут, limits-отчёт `{"summary": 60, "detail": 6, "balances": 6, "sales": 4}` (test_capture_retention.py); pinned-версии не затронуты (логика `plan_for_grain` не менялась) |
| F.5 Σcost_rub сверка (REQ-5) | PASS | аккумулятор стартует от заявления меры зерном (`COST_RUB_DECLARED_BY_GRAIN`, csv_reader.py:397-404); обязательность заявленной суммы у sales и запрет ключа у прочих - единая механика `("cost_rub", declared, actual)` в `_verify_structure` (writer.py:294-301); `checksum_cost_rub Numeric(28,2)` - тест типа; рассинхрон при идемпотентной переобработке ловится (`_resolve_existing`, writer.py:333-356) |
| F.8 контракт v1.4.0 (REQ-8) | PASS | §3.6: 15 колонок и порядок дословно = `COLUMNS_SALES` (csv_reader.py:93-108); заголовок единственный (`HEADER_VARIANTS_BY_GRAIN` :147); знак/NULL/day/сентинелы/Σ - согласованы с кодом; §4.5 - согласован с `_verify_structure`; §7.2 - документарная запись источника №9, `source_code` вне перечня §5; история версий 1.3.0→1.4.0 MINOR - принцип I (добавление зерна = MINOR, подтверждение консумера) |
| F.9 K1-K6 дословно (REQ-9) | PASS | `SALES_CASE_LINES` - raw-провода из кейс-файла соседей, включая вторую строку K1 и K2 с пустым `cost_rub`; 201/accepted/чтение API с новыми колонками (`test_sales_case_lines_are_published_verbatim`, test_capture_load.py); сентинелы раскрыты, мета соседей хранится как прислана |
| Безопасность/секреты | PASS | секретов нет; новая функциональность внутри защищённого роутера (П5 не нарушена - новых открытых эндпоинтов нет, только расширение модели/параметров); `CaptureMeta`/мета соседей не интерпретируется (принцип VI) |
| Принципы | PASS | П1-П6 не затронуты; принцип I (MINOR без бэкфилла, консумер уведомляется контрактом §7.2); принцип II (чтение без посредников); принцип III (аудит `PurgeRun.sales_limit`, откат с отказом до DDL); принцип V (схема только миграцией, в приложении миграции нет) |
| Переиспользование | PASS | словари-по-зерну (`COLUMNS_BY_GRAIN`, `HEADER_VARIANTS_BY_GRAIN`, `MASS_FINE_DECLARED_BY_GRAIN`, новые `COST_RUB_DECLARED_BY_GRAIN` / `MEASURES_MAY_BE_NEGATIVE_BY_GRAIN` / `NULLABLE_TEXT_BY_GRAIN`) - по прецеденту F17, без дублирования; CHECK-ветвь четвёртая с тем же именем (канон 0011), не второй CHECK; ветки запросов не дублируются; `validate_purge_params`/`PurgePlan` расширены, не скопированы |

## nit

Не влияет на приём; перенос пачкой в `docs/backlog.md` планирующим окном:

- `src/app/capture/queries.py:41-46` (nit) - `RESPONSE_COLUMNS_BY_GRAIN` для sales
  возвращает голые `COLUMNS_SALES`, а не расширенный состав (в отличие от
  summary/detail, у которых расширенный заголовок). Несогласованность умеренная:
  колонок 15 и хватает для чтения соседями (критерий №3) - расширенный состав добавит
  пустые `wh_*`. Фикс: не менять сейчас; при следующей фиче чтения - составить
  sales-вариант с комментариями.
- `src/app/capture/writer.py:294-301` (nit) - пары (мера, declared, actual) в
  `_verify_structure` растут линейно с зернами; при следующем добавлении меры стоит
  вынести в словарь-по-зерну. Не блокирует.
- `tests/test_capture_retention.py` (nit) - прямого теста «sales-версии в одном
  retention-прогоне не трогают balances-лимит» (или наоборот) нет; отдельность
  гарантирована структурой `plan_for_grain` per-grain. Фикс: одна параметризованная
  строка в backlog при следующем прогоне ретенции.
- `src/app/capture/csv_reader.py:469-474` (nit) - «стоимость» ветки `cost_rub` -
  `dict`-lookup на каждой строке; на объёмах 87k строк это ничтожно, но конвейер
  мер `mass_fine_g` построен на прямом члене (`self.checksum_mass_fine_g`). Не блокирует.

## Архив

### Окно 029 - свежий взгляд (этот прогон)

Ревью свежим взглядом по мандату: баги/логика, безопасность/секреты, принципы
(AGENTS.md + .specify/memory/constitution.md), переиспользование, стиль, соответствие
брифу `docs/task-specs/029-capture-sales-grain.task-spec.md`. Инкремент `953ec81..HEAD`,
предмет: src/app/capture/*, routers/capture.py, config.py, db/models.py, миграция 0017,
tests/*, контракт capture-csv-format.md v1.4.0.must_fix не найдено; should_fix нет;
nit - 4 позиции, пачкой в backlog.

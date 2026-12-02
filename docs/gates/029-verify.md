# Вердикт гейта — фича `029` «F20 — зерно sales (факт продаж соседей) в регистре захвата»

## Круг 1 — АКТУАЛЬНЫЙ ВЕРДИКТ

verdict: **PASS**
commit: `22c3959` (продуктовый SHA инкремента; прогон — на рабочем дереве, HEAD на момент
прогона ушёл до `7f92fc3`: `git diff 22c3959..7f92fc3` — только docs, `src/` не менялся,
числа относятся к `22c3959`)
base: `953ec81`
предыдущий круг: нет — первый прогон
gate: `/speckit-verify` → субагент-гейт (verify), **один** прогон, без перезапусков
run: `2026-12-02`, область — инкремент `953ec81..22c3959` (продукт: `909b753` —
feat П.1–П.7/П.9, `22c3959` — docs П.8 контракт v1.4.0)
вне предмета: `2c7776e` (канон-роллаут README агентов, решение владельца 02.12, в main до
работы окна); после продуктового SHA: `e84170a` (заморозка — вход гейта), `949246b`
(docs-поправка версии v1.7.0→v1.4.0: ТЗ соседей, роадмап, §7 — предмет-смежная
документарная правка), `25f84eb` + `7f92fc3` (замер/роллаут мета-чата, упали во время
прогона; docs-only, вне фичи)
suite: `1016 passed / 0 failed / 0 errors / 0 skipped` — команда
`.venv/Scripts/python -m pytest -q` (583.60 с; `11 deselected` — маркер slow, вне
гейтящего набора); `.venv/Scripts/python -m ruff check src tests` — All checks
passed

Числа совпали с заморозкой `docs/handoff/029-freeze.md` один в один: 1016 = 944 (база 027)
+ 72. Состав прироста подтверждён сборкой: `pytest --collect-only` по 7 затронутым
тест-файлам — 330 тестов = 28 (новый `test_migration_0017_capture_sales.py`) + 114
(`unit/test_capture_csv_reader.py`, 91→114) + 57 (`test_capture_schema.py`, 44→57) + 70
(`test_capture_load.py`, 60→70) + 14 (`test_migration_0012_…wh_type.py`, 16→14) + 37
(`test_capture_retention.py`, без прироста) + 10 (`test_capture_purge_audit.py`, без
прироста) → 28+23+13+10−2 = **+72**. Время прогона 583.60 с против 643.53 с в заморозке —
загрузка машины, состав тот же. `skip` — 0.

Наблюдательные скрипты standards-hooks (CLI-режим `--gate`; PostToolUse-замечания
разработки модель не видела — здесь их видит родительская сессия):

- `node .agents/plugins/standards-hooks/scripts/task-spec-complete.mjs --gate .
  docs/task-specs/029-capture-sales-grain.task-spec.md` → **пусто** (мандат окна
  заполнен по канону).
- `node .agents/plugins/standards-hooks/scripts/task-spec-complete.mjs --gate .
  docs/task-specs/sales-capture-spec.md` → **«БРИФ НЕПОЛОН»** (нет шапки «Номер окна»,
  «Состав пачки», «Откуда читать», «База инкремента»). Файл — копия ТЗ соседей с нашим
  ответом, создан ДО окна (`0c2879d`/`ab1fb51`, до базы `953ec81`); инкремент тронул
  одну строку (поправка версии, `949246b`). Это НЕ мандат: хук трактует любой `.md`
  в `docs/task-specs/` как бриф → must_fix №1 (docs-only, до MR). Тот же класс у
  `docs/task-specs/sales-capture-edge-cases.md` (вне инкремента, замечание
  воспроизводится тем же скриптом).
- `node .agents/plugins/standards-hooks/scripts/process-set-budget.mjs --gate .` →
  **пусто** (чисто).
- `node .agents/plugins/standards-hooks/scripts/posttool-check.mjs --gate . <файлы
  инкремента>` → **пусто** (конфига `.agents/posttool-check.json` нет — норма).

### Ограничения утверждения

- Серверные интеграционные тесты — in-memory SQLite, не MS SQL (грабля «SQLite не
  воспроизводит MS SQL»): DDL миграции 0017 провалидирован компиляцией под
  `mssql.dialect()` и поведенческими тестами на SQLite; накат на копии MS SQL и деплой —
  человек (runbooks); живой приём выгрузки соседей — после деплоя (заморозка «НЕ СДЕЛАНО»,
  осознанно).
- `11 deselected` — маркер slow (нагрузочные объёмные), состав не менялся с 024–027,
  отдельная команда `.venv/Scripts/python -m pytest -m slow`; `skip` — 0.
- Ретенция `sales`: пара (зерно, лимит) проходит ТОТ же код-путь, что протестирован посевом
  balances (`test_balances_limit_is_counted_independently`, 8 версий → чистка до 6);
  прямого посева sales-версий в ретенционных тестах нет — покрытие: limits-отчёт
  `{"sales": 4}`, журнал `sales_limit`, зерн-агностичный golden `plan_for_grain`
  (не менялся, зелёный). Правило структурно идентично balances (F17) — различие только
  в значении словаря; отмечено как ограничение, не как FAIL.
- Числа Σ пересчитаны вручную независимо от теста (см. REQ-3/REQ-5): Σ по кейс-строкам
  K1–K6 — Σ`qty_pcs` = 1.000, Σ`mass_g` = −7.360, Σ`cost_rub` = 7723.95 (6 непустых
  ячеек из 7, K2-NULL вне суммы, знаки возвратов K1 учтены, форма `−54155.980` →
  `−54155.98` сходится численно).
- `posttool-check`: конфига нет — скрипт молчит; это норма, не «проверка прошла».
- HEAD двигался во время прогона (`25f84eb`/`7f92fc3` — docs-only мета-чата): `src/`
  идентичен `22c3959`, числа привязаны к продуктовому SHA.

## must_fix

1. `docs/task-specs/sales-capture-spec.md` (и рядом `sales-capture-edge-cases.md`) —
   замечание хука `task-spec-complete.mjs` «БРИФ НЕПОЛОН»: файлы соседей (ТЗ + кейс-файл)
   лежат в `docs/task-specs/`, который хук трактует как каталог мандатов. Структура
   создана до окна (`0c2879d`/`ab1fb51`), инкремент тронул 1 строку. Правка docs-only до
   MR: вынести соседские документы из `docs/task-specs/` (например, в `docs/` или
   `docs/partners/`) — либо отдельное решение владельца по исключению; при переносе
   обновить ссылки в брифе 029 («Откуда читать») и контракте §7.2. Продуктовый код не
   затрагивает, REQ не касается (прецедент: 027-verify, must_fix №1 docs-only при PASS).

## deferred

пусто (находок сверх мандата в предмете изменения нет).

## Правки после PASS

пусто

## Трасса REQ → код → проверка

Трасса собрана по брифу `docs/task-specs/029-capture-sales-grain.task-spec.md`
(REQ-1..REQ-9 ↔ П.1–П.9); все проверки реально прогнаны (`pytest -q` → 1016, ruff →
чист), кейс-строки K1–K6 сверены с `docs/task-specs/sales-capture-edge-cases.md`
посимвольно, числа Σ пересчитаны вручную.

| REQ | Код (путь:строка) | Проверка (команда + результат) | Итог |
|---|---|---|---|
| **REQ-1** (П.1) регистрация зерна `sales`: `GRAINS` + `COLUMNS_SALES` — 15 колонок ДОСЛОВНО из кейс-файла; ровно один заголовок (`HEADER_VARIANTS_BY_GRAIN`); `COLUMNS_BY_GRAIN`; `RESPONSE_COLUMNS_BY_GRAIN` — новые колонки в API-чтении (критерий соседей §3 «чтение без отдельной ветки»); `mass_fine_g` wire-None | `src/app/capture/models.py:39-40` (GRAIN_SALES/GRAINS); `src/app/capture/csv_reader.py:96-113` (COLUMNS_SALES), `:114-117` (COLUMNS_BY_GRAIN), `:143-147` (заголовок-варианты: sales → один вариант), `:156-160` (MASS_FINE_DECLARED_BY_GRAIN: sales False — wire-None), `:213-219` (NULLABLE_TEXT_BY_GRAIN: channel/dept_group); `src/app/capture/queries.py:42-46` (RESPONSE_COLUMNS_BY_GRAIN), `:220` (сериализация cost_rub) | `pytest -q` → 1016: unit `test_sales_rows_are_parsed_into_storable_values` (15 колонок, wire-None → NULL), `test_sales_header_mismatch_hint_names_the_only_header` (подсказка без «ИЛИ»); интеграция `test_sales_capture_is_published` (`test_capture_load.py:1157`, 201/accepted/checksums), чтение API с `contractor_ref`/`dept_group`/`channel`/`cost_rub` в `test_sales_case_lines_are_published_verbatim` (`:1177`). Состав `COLUMNS_SALES` сверен с заголовком кейс-файла и брифом дословно | **PASS** |
| **REQ-2** (П.2) знак мер ТОЛЬКО у `sales` (нетто, K1); у `summary`/`detail`/`balances` неотрицательность — регресс; правило по зерну | `csv_reader.py:177-183` (MEASURES_MAY_BE_NEGATIVE_BY_GRAIN), `:292-294` (`self._negative_ok`), `:587-597` (`_parse_measure`: знак при `negative_ok`, предел симметричный ±MEASURE_MAX), `:612-621` (`_parse_optional_measure`) | `pytest -q` → 1016: unit `test_sales_measures_may_be_negative` (`:702` — отрицательные qty/mass/cost у sales приняты), `test_negative_measures_stay_rejected_for_other_grains` (`:711` — 422 row_invalid у summary/detail/balances); интеграция `test_sales_negative_measures_stay_rejected_for_other_grains` (`test_capture_load.py:1274` — 422, регистр нетронут); K1 хранится отрицательным: `stored[0]` = −1.000/−3.810, cost −38677.07 (`:1177`) | **PASS** |
| **REQ-3** (П.3) `cost_rub` NUMERIC(18,2), NULL-семантика: пустая = NULL ≠ 0 (K2); NULL-строки вне Σ; колонка nullable | `csv_reader.py:254-257` (COST_RUB_SCALE=2, COST_RUB_MAX), `:269-270` (_ZERO_COST_RUB — заявленный ноль в шкале меры), `:624-664` (`_parse_cost_rub`: пустая → None, экспонента/точность/16 целых — 422); `src/db/models.py:737` (Numeric(18,2) nullable); миграция `0017_capture_sales.py` (та же колонка) | `pytest -q` → 1016: unit `test_sales_cost_rub_scale_is_two_digits` (`:742` — `14758.000`→`14758.00` проходит, `14758.001` → 422), `test_sales_cost_rub_limit_is_16_integer_digits`/`…exponent…` (`:760+`), `test_sales_null_cost_rub_is_none_and_outside_the_sum` (`:777` — NULL ≠ 0, вне Σ, все пустые → Σ 0.00 не NULL); интеграция K2 в БД `is None` (`test_capture_load.py:1177`); миграционные тесты DDL. **Ручной пересчёт** K1–K6: Σ`cost_rub` = 7723.95 (6 непустых ячеек) — совпал с эталоном теста | **PASS** |
| **REQ-4** (П.4) миграция 0017: имя ≤ 32, `down_revision=0016_plan_version`; 3 колонки `capture_row` + `sales_limit` в журнал; 4-я ветвь CHECK; литералы models↔миграция тройной сверкой; тест длин id | `migrations/versions/0017_capture_sales.py` — `revision="0017_capture_sales"` (17 симв. ≤ 32), `down_revision="0016_plan_version"`; `CHECK_CONDITION` (4 ветви, чужие зерна — 3 новые колонки NULL), `CHECK_CONDITION_PREVIOUS` (дословно 0012); ветвление диалектов mssql/SQLite; downgrade-guard `_assert_no_sales_data` | `pytest -q` → 1016: `tests/test_migration_0017_capture_sales.py` — 28 тестов: `:225` (цепочка 0016→0017), `:229` (id ≤ 32), `:239` (nullable-колонки без бэкфилла), `:274` (sales-строки до/после), `:296` (CHECK принимает все 4 зерна), `:334/353/379` (битые sales-строки / новые колонки у чужих зерён / прежние правила), `:398` (обратимость), `:438/500` (guard на живые данные), `:519-557` (компиляция CHECK/DDL под `mssql.dialect()`), `:577-591` (литерал CHECK == models; модели компилируются; downgrade дословно 0012) | **PASS** |
| **REQ-5** (П.5) Σ`cost_rub`: аккумулятор от ЗАЯВЛЕНИЯ меры (только sales); NULL-строки вне; заявленная сумма обязательна — сверка `_verify_structure`; `checksum_cost_rub Numeric(28,2)`; идемпотентность; Σ`mass_fine_g` у sales не валидируется (ключ не присылать — как balances) | `csv_reader.py:166-171` (COST_RUB_DECLARED_BY_GRAIN), `:404` (старт `_ZERO_COST_RUB` от заявления зерна), `:498` (аккумуляция — NULL-строки мимо); `src/app/capture/writer.py:300` (_verify_structure: cost_rub в общем цикле сверки), `:336` (идемпотентный повтор сравнивает checksum_cost_rub), `:267` (запись версии); `src/db/models.py:623` (Numeric(28,2)) | `pytest -q` → 1016: интеграция `test_sales_cost_rub_mutation_is_a_checksum_defect` (`:1321` — 422 checksum_mismatch), `test_sales_missing_cost_rub_key…` (`:1342` — нет ключа у sales → 422), `test_sales_declared_cost_rub_key_at_other_grains…` (`:1364` — ключ у summary → 422), `test_sales_non_empty_mass_fine_cell_is_rejected` (`:1386` — 422 row_invalid); unit `test_sales_sums_declared_measures_only` (`:790` — Σcost_rub у sales, Σmass_fine_g None, у прочих Σcost_rub не стартует); 6 golden write-payload расширены `checksum_cost_rub: null` (не-sales). **Ручной пересчёт**: знаки возвратов K1 в Σ учтены (−54155.98, −38677.07), K2-NULL не входит, Σ = 7723.95 | **PASS** |
| **REQ-6** (П.6) ретенция `sales` старт 4: настройка с дефолтом 4; пара (зерно, лимит) в `plan_retention`/`validate_purge_params`; `sales_limit` в журнале прогона; StrictInt-поле роутера; golden `plan_for_grain`; pinned не трогаются | `src/app/config.py:50` (capture_retention_sales_limit=4); `src/app/capture/retention.py:289` (параметр), `:307-336` (пары зерно-лимит: GRAIN_SALES/sales_limit); `src/app/capture/purge.py:133, 328` (журнал: sales_limit в CapturePurgeRun); `src/app/routers/capture.py:334` (StrictInt), `:435` (дефолт настроек); `src/db/models.py:847` (колонка); `src/app/capture/models.py` (PurgePlan/Outcome/validate_purge_params: sales_limit) | `pytest -q` → 1016: `tests/test_capture_retention.py:561` — `report["limits"] == {"summary": 60, "detail": 6, "balances": 6, "sales": 4}` (дефолт применён и отражён); `tests/test_capture_purge_audit.py:98-131` — `sales_limit: 3` запроса записан в журнал прогона; golden `plan_for_grain` (`test_capture_purge_plan_golden.py` + `golden/capture_purge_plan.json`) НЕ менялся и зелёный — правило зерн-агностично; pinned-тесты (`test_resumed_version_is_purged_even_when_pinned` и др.) без правок, зелёные. Ограничение — см. выше (прямого посева sales-версий нет, код-путь общий с balances) | **PASS** |
| **REQ-7** (П.7) day=1 только у `sales`: period — первое число месяца; нарушение → 422 `row_invalid`; у summary/detail день любой — регресс | `csv_reader.py:504-510` (`_parse_value`: sales + `parsed.day != 1` → `_reject` «первое число месяца», column period) | `pytest -q` → 1016: unit `test_sales_period_must_be_first_day_of_month` (`:722` — `2026-11-15` → 422 row_invalid/period), `test_other_grains_keep_any_day_of_month` (`:734` — summary/detail принимают любой день); все K-строки несут `2026-11-01` и приняты (`:1177`) | **PASS** |
| **REQ-8** (П.8) контракт v1.4.0 MINOR: §3.6 зерно sales (полные правила приёма), §4 Σ`cost_rub` с NULL-семантикой, §7 источник №9 «Продажи» (source_code документарно), история версий | `specs/008-registr-zahvata-vyborki/contracts/capture-csv-format.md` — шапка «Версия контракта: 1.4.0» (2026-12-02); §2 `checksums.cost_rub` (обязателен iff grain=sales); §3.6 (15 колонок, сентинелы, NULL-политика, знак любой только sales, day=1, шкала 18,2, Σ); §4 п.5 (NULL-строки вне Σ, отсутствие ключа = расхождение); §7.2 источник №9; история 1.3.0 → 1.4.0 | Диф документа в инкременте (`22c3959`); правила §3.6 сверены с кодом пункт-в-пункт (заголовок `COLUMNS_SALES`, сентинел 32 нуля, NULL-политика channel/dept_group, знак, day=1, шкала 2, Σ обязательна, wire-None mass_fine_g) и с тестами. Отступление версии (бриф требовал v1.7.0, реализовано v1.4.0 — ошибка нумерации планирования: v1.6.0 у другого контракта, база линии — v1.3.0) задокументировано в заморозке «ОТСТУПЛЕНИЯ» и бриф поправлен тем же коммитом `22c3959` — допустимое отклонение по брифу | **PASS** |
| **REQ-9** (П.9) тесты: фикстуры sales; publish-блок по образцу balances (заголовок, вариации, мутация сумм, регистр, знак 422/приём); schema-CHECK (accepted, NULL-ветки, типы, 4 зерна); миграция; кейс-строки K1–K6 ДОСЛОВНО в тестах приёмника | `tests/fixtures_capture.py` (sales: make_row/rows_to_csv/checksums/make_capture, `cost_rub_checksum` — Σ непустых, квантование 2); `tests/test_capture_load.py:1087-1121` (SALES_CASE_LINES), `:1157-1450` (publish-блок sales: позитив, лишняя колонка, мутация Σ, отсутствие/чужой ключ cost_rub, непустая mass_fine_g, регистр литерала, идемпотентность, регресс знака); `tests/test_capture_schema.py:675-807` (CHECK: accepted/NULL contractor/чужие поля/свои ссылки/аддитивность/типы mssql); `tests/test_migration_0017_capture_sales.py` (28) | `pytest -q` → 1016 зелёный; K1–K6 сверены с кейс-файлом посимвольно (7 raw-строк: обе строки K1, K2 с пустой cost_rub, K3/K4, K5 сентинел+группа '00000', K6) — приняты дословно: 201/accepted/7 строк, `unknown_analytic_group_codes == ["00000"]`, сентинел `bytes(16)`, NULL-ветки channel/dept_group, чтение API; golden ×6 расширены checksum_cost_rub | **PASS** |

## Архив

нет — первый круг.

# Заморозка и передача — фича `017` (приём зерна `balances`)

```text
БАЗА: b34bcd468d08e1f7a50f2eb03f8f22c951d7131c
ФАЗА: реализация, завершена (полный SDD: specify → clarify → plan → tasks → implement);
      гейты не проводились
SHA: 85258f4eec54b2613b7530fba811a953ecf6c87b (коммит реализации)
ТЕСТЫ: .venv\Scripts\python.exe -m pytest -q -> 771 passed / 11 deselected
  SKIP: 11 deselect — маркер slow (нагрузочные test_capture_load_volume ×7,
        test_capture_purge_volume ×4); вне прогона по умолчанию (pyproject: addopts
        -m 'not slow'); прогонялись отдельно на объёме в фазе 016, F17 объёмной
        механики не добавляет (потоковый разбор прежний)
СОСТАВ ЧИСЛА: было 708 базы (T001) + 63 новых = 771
СОСТАВ КОММИТА: migrations/versions/0011_capture_balances.py; src/db/models.py;
  src/app/capture/{models,csv_reader,queries,retention,purge}.py; src/app/config.py;
  src/app/routers/capture.py; tests/fixtures_capture.py;
  tests/test_migration_0011_capture_balances.py; tests/test_capture_schema.py;
  tests/unit/test_capture_csv_reader.py; tests/unit/test_capture_payload.py;
  tests/golden/capture_write_payload_balances.json; tests/test_capture_load.py;
  tests/test_capture_read.py; tests/test_capture_retention.py; specs/017-*/tasks.md
СДЕЛАНО: мандат целиком — (1) приём grain=balances: enum, фиксированный 13-колоночный
  заголовок, парсер, NULL-политика wh_type_rest, идемпотентность/конфликты, отказ
  НЕ-пустой mass_fine_g; (2) миграция 0011: 5 nullable-колонок, снятие NOT NULL
  channel/analytic_* с компенсирующим расширением CHECK (та же константа), откат с
  guard; (3) чтение по зерну одним кодовым путём (RESPONSE_COLUMNS_BY_GRAIN);
  (4) ретенция: capture_retention_balances_limit=6, третий проход plan_retention,
  balances_limit в запросе/плане/отчёте; (5) REQ-5: аккумулятор mass_fine от объявления
  меры (MASS_FINE_DECLARED_BY_GRAIN), checksum_mass_fine_g у balances = NULL;
  golden balances по образцу соседей + регресс существующих golden'ов без правок;
  контракты 008/009 MINOR; mssql.dialect() компиляция DDL/CHECK
НЕ СДЕЛАНО: приёмка на бою — планирующий чат после повторного publish соседей
  (их три критерия §3 ТЗ + наш регресс + проверка лимита ретенции); push — по слову
  владельца
ОТЛОЖЕНО: —
ОТКРЫТО: —
ДАЛЬШЕ: гейты verify + review на этой заморозке (база дифа — БАЗА..SHA выше);
  предел три прогона; при PASS не правится ничего; вердикты — docs/gates/017-*.md
ГРАБЛИ:
  - LargeBinary(16) без with_variant(mssql.BINARY(16)) компилируется в IMAGE с
    потерянной длиной — поймано компиляцией под mssql.dialect(), правка в миграции 0011
  - явное заполнение NULL у balances затирало распарсенный nomenclature_ref (он в
    COLUMNS_DETAIL_EXTRA) — поймано юнит-тестом, исправлено COLUMNS_DETAIL_ABSENT_IN_BALANCES
  - read-only mssql этого окна смотрит на BI-сервер соседей: боевые числа регистра
    недоступны из окна (строк balances на бою нет по брифу; миграция без бэкфилла —
    числа на логику не влияют)
```

> База инкремента для гейтов: `b34bcd4..HEAD` на момент коммита реализации. Границы и
> решения — `docs/task-specs/017-capture-balances-grain.task-spec.md`; трассировка —
> `specs/017-capture-balances-grain/` (spec/plan/research/data-model).

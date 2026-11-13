# Заморозка и передача — фича `017` (приём зерна `balances`)

```text
БАЗА: b34bcd468d08e1f7a50f2eb03f8f22c951d7131c
ФАЗА: гейты, завершена (verify PASS круг 1, review PASS круг 1); работа окна закрыта
SHA: 85258f4eec54b2613b7530fba811a953ecf6c87b (код) + вердикты/доки после
ТЕСТЫ: .venv\Scripts\python.exe -m pytest -q -> 771 passed / 11 deselected
  SKIP: 11 deselect — маркер slow (нагрузочные test_capture_load_volume ×7,
        test_capture_purge_volume ×4); вне прогона по умолчанию (pyproject: addopts
        -m 'not slow'); после волны правок review самотест повторён — то же число
СОСТАВ ЧИСЛА: было 708 базы (T001) + 63 новых = 771
СОСТАВ КОММИТА: код — migrations/versions/0011_capture_balances.py, src/db/models.py,
  src/app/capture/{models,csv_reader,queries,retention,purge}.py, src/app/config.py,
  src/app/routers/capture.py, tests/* (+golden balances); доки — specs/017-*/,
  контракты 008/009 (MINOR), docs/gates/017-{verify,review}.md, docs/backlog.md
СДЕЛАНО: мандат целиком — приём grain=balances (заголовок фиксированный 13 колонок,
  NULL-политика, идемпотентность/конфликты, отказ НЕ-пустой mass_fine_g); миграция 0011
  (5 nullable-колонок, снятие NOT NULL channel/analytic_* с компенсирующим CHECK,
  обратимый откат с guard); чтение одним кодовым путём; ретенция balances=6 третьим
  лимитом; REQ-5 аккумулятор от объявления меры; golden balances + регресс без правок;
  mssql.dialect() компиляция; гейты: verify PASS (must-fix нет), review PASS (S1/S2/N2
  устранены в волне после PASS с тем же числом зелёных, N1 → backlog)
НЕ СДЕЛАНО: приёмка на бою — планирующий чат после повторного publish соседей (их три
  критерия §3 ТЗ + наш регресс + проверка лимита ретенции); MR открывает оператор;
  push всего инкремента (включая src/) — по слову владельца
ОТЛОЖЕНО: N1 header_mismatch-подсказка для одиночного заголовка — docs/backlog.md
ОТКРЫТО: —
ДАЛЬШЕ: слово владельца на push; MR оператором (диф b34bcd4..HEAD); приёмка 135 после
  повторного publish соседей — планирующим чатом; напомнить соседям: ключ mass_fine_g
  в checksums balances не присылать (иначе 422)
ГРАБЛИ:
  - LargeBinary(16) без with_variant(mssql.BINARY(16)) компилируется в IMAGE с
    потерянной длиной — поймано компиляцией под mssql.dialect()
  - явное заполнение NULL у balances затирало распарсенный nomenclature_ref (он в
    COLUMNS_DETAIL_EXTRA) — поймано юнит-тестом
  - read-only mssql этого окна смотрит на BI-сервер соседей: боевые числа регистра
    недоступны из окна (строк balances на бою нет; миграция без бэкфилла)
```

> База инкремента для MR: `b34bcd4..HEAD`. Трассировка — `specs/017-capture-balances-grain/`;
> вердикты — `docs/gates/017-verify.md` (PASS), `docs/gates/017-review.md` (PASS).

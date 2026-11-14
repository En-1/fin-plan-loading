# Заморозка окна `018` — пустой `wh_type` у balances (F17.1)

```text
База: a8f9e44f85d8d998d4b69e3ede5ba56b84f77728
Статус: работа завершена (REQ-1..REQ-3 реализованы); это окно вердикты не пишет
SHA: 552bb6d (код/тесты/контракты/бэклог) + заполнение этой заморозки после
Тесты: .venv\Scripts\python.exe -m pytest -q -> 788 passed / 11 deselected
  SKIP: 11 deselect — маркер slow (объёмные test_capture_load_volume ×7,
        test_capture_purge_volume ×4); исключены по умолчанию (pyproject: addopts
        -m 'not slow'); окно их не трогало — в число не входят
Состав числа зелёных: было 771 (база a8f9e44) + 17 новых = 788: 16 в
  tests/test_migration_0012_capture_balances_wh_type.py + 1 publish-позитив
  (test_balances_rows_with_empty_wh_type_are_published_as_null). Переквалифицированы
  БЕЗ изменения числа: негатив unit-уровня «пустой wh_type → 422» (теперь приём NULL,
  лимит 30 остался негативом, параметризован на оба поля) и schema-негатив «без wh_type →
  IntegrityError» (теперь приём CHECK-инвариантом). ruff check src tests — чист.
Затронутые файлы: код — src/app/capture/csv_reader.py, src/db/models.py,
  migrations/versions/0012_capture_balances_wh_type.py; тесты —
  tests/test_migration_0012_capture_balances_wh_type.py (новый),
  tests/unit/test_capture_csv_reader.py, tests/test_capture_schema.py,
  tests/test_capture_load.py, tests/unit/test_capture_payload.py,
  tests/golden/capture_write_payload_balances.json; доки — specs/008-*/
  contracts/capture-csv-format.md (v1.2.1), specs/017-*/spec.md, docs/backlog.md
Содержание: REQ-1 — `wh_type` из REQUIRED_TEXT в NULLABLE_TEXT (пусто → NULL,
  симметрично wh_type_rest; непустое — прежняя проверка ≤30); REQ-2 — миграция 0012:
  ветка balances в ck_capture_row_grain_matches_references без `wh_type IS NOT NULL`,
  drop/create с WITH CHECK (mssql) / batch (SQLite), downgrade возвращает текст 0011
  ДОСЛОВНО + guard-отказ до DDL при живых NULL-строках (принцип III); тесты: up-down-up
  на непустых таблицах, сведение литералов models ↔ 0012 ↔ 0011 (грабля F8.3),
  компиляция CHECK и DDL замены под mssql.dialect(); REQ-3 — контракт §3.5: пункт про
  wh_type (пусто = NULL по построению источника), версия 1.2.1 + строка истории;
  спека 017: действующие поправки F17.1 в FR-002/FR-006 и переформулировка SC-002
  (пустой wh_type — приём, не отказ); golden balances пополнен 4-й строкой с пустым
  wh_type (суммы 9.000 / 8.490). Регресс summary/detail и непустого wh_type — без
  правок ожиданий.
Не сделано (по мандату): деплой миграции 0012 (человек) и повторный publish соседей
  той же версии 20261114T060319 + приёмка F17 — планирующий чат после гейтов;
  вердикты docs/gates/018-{verify,review}.md — отдельные окна планирующего чата.
Бэклог: исторические артефакты окна 017 (data-model.md, quickstart.md п.4, tasks.md)
  описывают прежнюю обязательность wh_type — строка в docs/backlog.md
Гейты: verify + review (маркер `[Δ]`-малое) — запускаются планирующим чатом ПОСЛЕ
  этого окна; дифф инкремента: a8f9e44..HEAD; вход гейтов — эта заморозка
Риски: WITH CHECK на живых ~511 тыс. строках регистра — метаданная операция без
  UPDATE и без LOB в условии (разбор грабли 10635 — в докстринге 0012); на бою
  выполняет человек при деплое; SQLite не воспроизводит MS SQL — компиляция под
  mssql.dialect() в тестах обязательна и сделана.
Заметки: golden и payload-тест — CRLF-файлы, правлены скриптом с сохранением концов
  строк; тест «схема миграции ↔ модели ЦЕЛИКОМ» не трогал — сведение литералов узкое
  (один CHECK), грабля «краснеет от каждой следующей миграции» не создаётся.
```

> Дифф для гейтов: `a8f9e44..HEAD`. Предмет и требования — бриф
> `docs/task-specs/018-balances-wh-type-null.task-spec.md` (маркер `[Δ]`-малое),
> основание — ТЗ соседей §12 (замер: 2 999 пустых из 326 197) и §13 (наш ответ:
> согласие, вариант А; окно двигает клетку `wh_type`, список правил §13 не пересмотрен).

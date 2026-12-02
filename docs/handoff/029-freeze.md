# Заморозка и передача — окно 029 «F20 — зерно sales (факт продаж соседей) в регистре захвата»

```text
БАЗА: 953ec81 (бриф окна — docs/task-specs/029-capture-sales-grain.task-spec.md)
ФАЗА: реализация, завершена (эта заморозка — вход гейтов verify+review)
SHA: 22c3959 (последний коммит фичи — контракт v1.4.0; инкремент 953ec81..22c3959 —
     3 коммита: 2c7776e канон-роллаут + 909b753 feat + 22c3959 docs; заморозка —
     коммитом следом)
ПОСТОРОННЕЕ В ДИФЕ ИНКРЕМЕНТА: 2c7776e — канон-роллаут README агентов
     (.agents/agents/README.md, решение владельца 02.12), в main ДО работы окна; НЕ
     продукт окна, файлы в add не входили; гейтам предмет не интересен
ТЕСТЫ (финальный прогон 02.12, один набор = одно число):
  .venv/Scripts/python -m pytest -q -> 1016 passed / 0 skipped / 11 deselected (643.53 с)
  SKIP: 0; DESELECT: 11 — маркер slow (нагрузочные объёмные: test_capture_load_volume.py,
    test_capture_purge_volume.py; addopts -m 'not slow'), состав не менялся с 024–027,
    вне гейтящего набора; отдельная команда: .venv/Scripts/python -m pytest -m slow
  .venv/Scripts/python -m ruff check src tests -> All checks passed
СОСТАВ ЧИСЛА:
  pytest: 1016 = 944 (база 027) + 72: +28 test_migration_0017_capture_sales.py (новый
    файл, REQ-4: DDL-компиляция под mssql, тройная сверка литералов↔models, CHECK-ветки
    4 зерён, sales_limit, guard/downgrade) + 23 unit/test_capture_csv_reader.py (91→114:
    заголовок/wire-None mass_fine_g, знак мер по зерну, cost_rub 18,2, NULL-строки, day=1)
    + 13 test_capture_schema.py (44→57: 3→4 зерна, новые колонки, CHECK) + 10
    test_capture_load.py (60→70: приём K1–K6 дословно из кейс-файла) − 2
    test_migration_0012_capture_balances_wh_type.py (16→14: balances-специфика сведена
    в общие параметризации); test_capture_retention.py 37→37 и test_capture_purge_audit.py
    10→10 — правки без прироста кейсов (limits + sales: 4, продажи в аудит), 
    test_migration_0005_purge.py 7→7 — адаптация без прироста
СОСТАВ КОММИТА (окно; каждый add+commit+push одной командой):
  909b753 feat(capture): П.1–П.7, П.9 — src/app/capture/{csv_reader,models,purge,queries,
    retention,writer}.py; src/app/routers/capture.py; src/app/config.py; src/db/models.py;
    migrations/versions/0017_capture_sales.py; tests/{fixtures_capture.py, golden/
    capture_write_payload_*.json ×6, test_capture_{load,retention,purge_audit,schema}.py,
    test_migration_{0005,0012,0017}_*.py, unit/test_capture_csv_reader.py}
  22c3959 docs(contract): П.8 — specs/008-registr-zahvata-vyborki/contracts/
    capture-csv-format.md (v1.3.0 → v1.4.0); docs/task-specs/029-capture-sales-grain.
    task-spec.md (действующая поправка версии)
  <следом> docs(handoff): эта заморозка
СДЕЛАНО (мандат П.1–П.9 ↔ REQ-1..REQ-9):
  П.1 (REQ-1, 909b753) — регистрация зерна sales: GRAINS + COLUMNS_SALES — 15 колонок по
    кейс-файлу соседей, вариант (а) 01.12 (models.py:40; csv_reader.py:96); варианты
    заголовков HEADER_VARIANTS_BY_GRAIN / COLUMNS_BY_GRAIN (csv_reader.py:118,147);
    RESPONSE_COLUMNS_BY_GRAIN — состав колонок API-витрины по зерну (queries.py:42–46);
    mass_fine_g — wire-None: колонка в заголовке ЕСТЬ, ячейки всегда пустые, ключа в
    meta.checksums нет (csv_reader.py:73,152,156)
  П.2 (REQ-2, 909b753) — знак мер ТОЛЬКО у sales: qty_pcs/mass_g/cost_rub могут быть
    отрицательными (нетто-семантика, K1 — возвраты/корректировки);
    MEASURES_MAY_BE_NEGATIVE_BY_GRAIN (csv_reader.py:176) — правило ПО ЗЕРНУ (прецедент
    словаря-по-зерну MASS_FINE_DECLARED_BY_GRAIN), а не поимённой мерой; у
    summary/detail/balances неотрицательность сохранена
  П.3 (REQ-3, 909b753) — cost_rub NUMERIC(18,2) и NULL-семантика: пустая ячейка = NULL
    ≠ 0 (K2, «мера не объявлена для строки»); NULL-строки в Σcost_rub НЕ входят, старт
    аккумулятора — 0.00 от ЗАЯВЛЕНИЯ меры зерном (COST_RUB_DECLARED_BY_GRAIN,
    csv_reader.py:163–165, 400–404); счётчик null-строк не ведётся (бриф: не сохраняется
    и не проверяется); колонка cost_rub nullable
  П.4 (REQ-4, 909b753) — миграция 0017_capture_sales (down_revision=0016_plan_version,
    версия ≤ 32): capture_row + contractor_ref BINARY(16) NULL (пустой контрагент —
    сентинел 16 нулей, это ЗНАЧЕНИЕ, а не отсутствие; прецедент balances), dept_group
    NVARCHAR(30) NULL, cost_rub NUMERIC(18,2) NULL; capture_purge_run.sales_limit NULL =
    без лимита (прецедент balances_limit, 0014); 4-я ветка CHECK
    ck_capture_row_grain_matches_references: sales — contractor_ref/nomenclature_ref/
    series_ref NOT NULL, поля чужих зерён NULL, dept_group/cost_rub — NULL допустимы
    (NULL-семантика источника); строки остальных зерён — три новые колонки строго NULL
    (инвариант аддитивности); литералы CHECK синхронны models тройной сверкой теста
    (db/models.py:735–797)
  П.5 (REQ-5, 909b753) — Σcost_rub: приём по правилам мер (паттерн REQ-5 F17 — cost_rub
    контролируется только у sales, у НЕ-sales публикации ключ в checksums ловится сверкой
    checksum_mismatch); заявленная сумма обязательна — сверка в _verify_structure
    (writer.py:297–300), идемпотентный повтор сравнивает checksum_cost_rub (:336);
    checksum_cost_rub Numeric(28,2) (db/models.py:623); Σmass_fine_g для sales НЕ
    объявлена — контроль «заявления» меры идёт по наличию ключа в meta.checksums, а не
    по заголовку
  П.6 (REQ-6, 909b753) — ретенция sales старт 4 (решение владельца 01.12): настройка
    capture_retention_sales_limit=4 (config.py:50); чтение и словари в plan_retention/
    validate_purge_params (retention.py:33, 307–336); sales_limit в журнале удаления
    (purge.py:133); StrictInt-порог запроса (routers/capture.py:334); golden
    plan_for_grain (test_capture_purge_plan_golden.py + golden/capture_purge_plan.json)
    НЕ менялся — чистое правило зерн-агностично (раздельность лимитов структурна),
    sales покрыт лимитами (limits {…, "sales": 4}, test_capture_retention.py:561) и
    прокачкой sales_limit; pinned-версии от удаления не тронуты
  П.7 (REQ-7, 909b753) — day=1 только у sales: period — бакет месяца факта, строго
    ПЕРВОЕ число (csv_reader.py:504–510); у summary/detail любой день (жёсткой проверки
    нет — регистр); нарушение → 422 row_invalid
  П.8 (REQ-8, 22c3959) — контракт v1.4.0 MINOR: §3.6 зерно sales (15 колонок,
    сентинелы, NULL-политика, day=1, мера cost_rub, Σcost_rub), §4 — Σcost_rub и
    NULL-семантика, §7 — источник №9 «Продажи» (source_code вне проверяемого перечня —
    приём документарный), история версий 1.3.0 → 1.4.0
  П.9 (REQ-9, 909b753) — тесты: захват sales (make_row/rows_to_csv/checksums/
    make_capture — fixtures_capture.py); publish-кейсы по образцу balances (заголовок,
    вариации ячеек, сверка суммы, ретенция, 422 не-sales / знак в sales); schema-CHECK
    (accepted, NULL-ячейки, типы, 4 зерна); миграция 0017 (mssql-компиляция, литералы,
    гребёнка id); тест-строки K1–K6 из кейс-файла соседей (sales-capture-edge-cases.md,
    живой прогон 1.12) — ДОСЛОВНО против приёмника: K1 отрицательный возврат (вторая
    строка тоже), K2 пустая cost_rub, K3/K4 ветки 2–4, K5 сентинел contractor_ref (32
    нуля) + сентинел-группа '00000', K6 mass_g ≠ qty_pcs × Вес серии
    (test_capture_load.py:1084–1111); 6 golden write-payload расширены checksum_cost_rub
    (null у не-sales)
СХЕМНЫЕ РЕШЕНИЯ (зафиксированы кодом и тестами):
  - три новые колонки capture_row с политикой «чужие зерна — строго NULL» (инвариант
    аддитивности): CHECK расширен 4-й веткой того же констрейнта, а не отдельным
  - ретенция: sales_limit — отдельная настройка на зерно (как balances_limit), НЕ общий
    порог; NULL в capture_purge_run = «без лимита»
  - знак мер и «заявленность» мер — словари НА ЗЕРНО, не поимённые колонки
ОТСТУПЛЕНИЯ ОТ БРИФА: одно — версия контракта: бриф требовал v1.7.0, реализация дала
  v1.4.0 (ошибка нумерации планирования: v1.6.0 стоит у другого контракта specs/001-…/
  register-contract.md (F18), capture-csv-format.md на базе — v1.3.0 (F19), MINOR от
  него — 1.4.0); бриф поправлен тем же docs-коммитом 22c3959 (действующая поправка в
  П.8), факт опровержения кодом зафиксирован здесь и доложен планирующему чату
НЕ СДЕЛАНО (осознанно, вне этого окна):
  - миграция 0017 на копии БД и деплой — человек (runbooks; DDL провалидирован тестом
    под mssql.dialect())
  - живой прогон приёма на MS SQL: серверные тесты — in-memory SQLite (грабля «SQLite
    не воспроизводит MS SQL»); реальный приём выгрузки соседей — после деплоя
ОТЛОЖЕНО: пусто (гейты не гонялись, находок сверх мандата в реализации нет)
ОТКРЫТО: гейты verify+review по этой заморозке не запускались — их запускает
  планирующее окно; вердикты docs/gates/029-{verify,review}.md ожидаются; вопросов
  владельцу из реализации не возникло
ДАЛЬШЕ: гейты verify + review одним SHA продуктового кода (22c3959, инкремент
  953ec81..22c3959; предмет [Δ]: миграция + write-payload + ретенция → оба гейта,
  GLM-5.3 · medium; посторонний канон-роллаут 2c7776e в дифе — не продукт окна); при
  PASS — MR открывает оператор; логика первого звена по продажам (домен 2/Э4, §3/§4
  соседей) — вне F20, отдельная фича
ГРАБЛИ:
  - знак мер — словарь НА ЗЕРНО (MEASURES_MAY_BE_NEGATIVE_BY_GRAIN), не поимённая мера:
    одна и та же колонка знаковая на sales и неотрицательная на прочих зернах
  - wire-None ≠ «колонки нет»: у sales mass_fine_g в заголовке ЕСТЬ (15 колонок), но
    всегда пустая; контроль заявления меры — по наличию ключа в meta.checksums, не по
    заголовку (у balances наоборот: нет в заголовке 13-колоночного — значит «не несёт»)
  - Σcost_rub стартует от ЗАЯВЛЕНИЯ меры зерном: все ячейки NULL → Σ = 0.00 в шкале
    меры (2 знака), а не NULL «меры нет» и не Decimal(0) без квантования
```

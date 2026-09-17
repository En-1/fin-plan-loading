# Заморозка и передача — фича `014` (F11.1, мера «Масса в чистоте»)

> Первое окно, проходящее через `docs/handoff/` и `docs/gates/` — оба каталога созданы этим окном.

```text
ФАЗА: реализация + гейты, ЗАВЕРШЕНО. /speckit-verify: round 1 FAIL (Н1/Н2 must_fix + Н3/Н4/Н5
     should_fix) → одна волна правок → round 2 PASS (docs/gates/014-verify.md) → правка текста
     спеки после PASS, не меняющая поведение (то же число зелёных). /speckit-review: PASS первым
     прогоном (docs/gates/014-review.md), два nit исправлены в этом же цикле (тоже не меняют
     поведение). Осталось: коммит по запросу оператора (T048).
SHA: HEAD на момент записи — ecbee67cdfb2191679bec8f417f193e60802707d (fa3447e..HEAD — база
     инкремента); реализация ЕЩЁ НЕ закоммичена — коммит делает оператор по явному запросу
     (CLAUDE.md: git-действия только по запросу владельца). После коммита эта строка обновляется
     тем же ходом, что и коммит, чтобы гейты запускались по СВЕЖЕЙ заморозке на итоговом SHA.
ТЕСТЫ: .venv/Scripts/python.exe -m pytest -q -> 661 passed / 11 deselected (deselect — маркер
     "slow", не входит в прогон по умолчанию, addopts = "-m 'not slow'", не связан с этим окном)
  SKIP: нет (0 skip)
СОСТАВ ЧИСЛА: было 636 базы (T001) + 25 новых = 661 итого — ЧИСЛО ИЗ ОДНОЙ КОМАНДЫ (реального
     прогона pytest), не из подсчёта `def test_` по дифу: статический подсчёт определений даёт
     другую (меньшую) цифру, потому что параметризованные тесты (`REJECTED_CASES` и т.п.)
     добавляют случаи БЕЗ новой функции — раунд verify отметил это расхождение, править нечего,
     авторитетен именно прогон. Основные добавления: 4 теста миграции 0008, 8 тестов новых
     классов TestFlatOutputAnnual/TestFlatOutputOperational (парсер), ~9 тестов REQ-5 (fineness) в
     test_planning_writer.py, 4 теста обнаруженных следствий/`mass_fine_g`-покрытия в
     test_planning_reconciliation.py и test_plan_output_batches.py (правки по Н1 verify), плюс
     точечные regression-тесты (старый блочный файл отклонён, dictionaries по mass_fine_g,
     сквозной HTTP-тест на REQ-5 по Н3 verify). Остальные правки в затронутых файлах —
     переименования/repoint существующих тестов (indicator="План остатков», новые координаты
     фикстур) без изменения их числа.
СОСТАВ КОММИТА (git status --short, ожидаемый):
  Новые:
    migrations/versions/0008_mass_fine_measure.py
    tests/test_migration_0008_mass_fine_measure.py
    specs/014-mass-fine-measure/  (spec.md, plan.md, research.md, data-model.md, contracts/,
                                    quickstart.md, checklists/, tasks.md)
    docs/handoff/014-freeze.md
  Изменённые (код):
    src/db/models.py — PlanOutputFact.mass_fine_g
    src/app/planning/models.py — PlanOutputRow.mass_fine_g
    src/app/planning/measures.py — MASS_FINE, MEASURE_CODES/RANGE/LABEL, BLOCK_LAYOUT_MEASURE
    src/app/planning/indicators.py — LAYOUT_BY_INDICATOR["План выпуска"]="flat", FLAT_LAYOUT_MEASURES
    src/app/planning/parser.py — _parse_flat_annual (была _parse_sales), _parse_flat_operational
      (новая, была _parse_operational), общие хелперы, пропуск пустых строк
    src/app/planning/template.py — _build_flat_annual (была _build_sales), _build_flat_operational
      (новая, была _build_operational), параметр year
    src/app/planning/writer.py — _fineness_problems, интеграция в build_write_payload
    src/app/planning/reconciliation.py — RegistryRow.mass_fine_g, fetch_current_registry_rows
    src/app/planning/queries.py — mass_fine_g в _batch_rows_statement и fetch_batch_rows (Н1)
    src/app/routers/plan_output.py — параметр year у GET /template
    web/src/api.ts — MeasureCode/PlanRow: + mass_fine_g (Н1, тип не должен лгать о полях)
    migrations/versions/0008_mass_fine_measure.py — unit «г»→«грамм» (Н4, согласованность с
      dict_plan_measure.unit остальных мер)
  Изменённые (документация — релизный гейт принципа I):
    docs/consumer-guide.md — v1.5.0, мера, семантика NULL, формула доли
    specs/001-registr-plan-vypuska/contracts/register-contract.md — v1.5.0, §3/§6/§7
    specs/001-registr-plan-vypuska/contracts/parsing-rules.md — §8, ссылка на дельту
    specs/007-shablony-i-filtry/contracts/template-endpoint-v1.md — «Дополнение F11.1» (Н2:
      контракт противоречил коду по параметру year и структуре листа «Плана выпуска»)
  Изменённые (тесты, обширная миграция фикстур — см. ГРАБЛИ):
    tests/fixtures_planning.py, tests/test_schema_plan_output.py,
    tests/test_migration_0006_contract_type.py, tests/golden/write_payload_{annual,operational}.json,
    tests/unit/test_planning_{parser,writer,template,reconciliation}.py,
    tests/test_plan_output_{load,batches,reconcile,template,dictionaries}.py,
    tests/test_plan_purge_{audit,chunks,delete,impact,read}.py
СДЕЛАНО (по предметам мандата REQ-1…REQ-6):
  - REQ-1: миграция 0008 — колонка mass_fine_g, seed меры + пары показателя; upgrade/downgrade/
    upgrade зелёный (test_migration_0008_mass_fine_measure.py, 4 теста); mssql-компиляция DDL
    проверена (T044): `mass_fine_g NUMERIC(18, 2) NULL` — без DEFAULT, без ветвления по диалекту.
  - REQ-2: indicators.FLAT_LAYOUT_MEASURES — данные вместо хардкода раскладки; План продаж без
    изменений (regression-тест), измерение и подпись мер — один источник (measures.MEASURE_LABEL).
  - REQ-3: годовая (_parse_flat_annual/_build_flat_annual) и оперативная
    (_parse_flat_operational/_build_flat_operational, БЕЗ колонки «Направление», сентинел «Итого»
    программный) плоские раскладки; round-trip шаблон→разбор закрыт тестами обеих форм.
  - REQ-4: пустая по мерам строка — пропуск (формальный критерий: обязательные измерения уже
    разобраны), не отказ; применено ко ВСЕЙ плоской раскладке (Clarifications spec.md) — «План
    продаж» тоже пропускает, тест обновлён предметно, не оставлен несовместимым; файл без единой
    строки с данными — отдельный детерминированный отказ.
  - REQ-5: writer._fineness_problems — «чистота без массы» и «чистота > массы» (нижняя граница —
    родовой MEASURE_RANGE, без дублирования сообщения); обе границы и «без массы» — негативные
    тесты; батч отклоняется целиком, ноль строк записано.
  - REQ-6: docs/consumer-guide.md и register-contract.md → v1.5.0 ДО этой заморозки (релизный
    гейт принципа I выполнен: гайд обновлён раньше, чем возможна первая боевая загрузка).
  Обнаружено и закрыто по ходу (не расширение мандата — механические следствия принятых решений,
  see spec.md → Assumptions «Обнаруженное...»):
  - /reconcile теряет агрегатную сверку годового «Плана выпуска» (extract_source_aggregates уже
    отдаёт [] для любого flat-показателя) — зафиксировано тестом
    (test_flat_output_has_no_aggregate_checks), НЕ скрыто.
  - GET /plan-output/template получил optional query-параметр `year` (нужен для предзаполнения
    периодов плоского шаблона «Плана выпуска») — вызов без параметра (текущий веб-интерфейс)
    продолжает работать, по умолчанию — текущий календарный год.
  - Массовая миграция ~9 тестовых файлов с блочных фикстур «Плана выпуска» на «План остатков»
    (для тестов блочной/агрегатной механики, не специфичной для флагманского показателя) или на
    новые плоские фикстуры (для тестов, реально проверяющих поведение «Плана выпуска») — не была
    оценена по объёму на фазе tasks.md; понадобилась, потому что «План выпуска» — показатель по
    умолчанию почти всех существующих HTTP/writer/reconciliation тестов.
ИСПРАВЛЕНО ПО /speckit-verify (round 1 → FAIL, одна волна правок → round 2 → PASS, вердикт
docs/gates/014-verify.md):
  - Н1 (must_fix): `mass_fine_g` не доезжала до `/batches/rows`/`/batches/export` — колонка
    появлялась в шапке выгрузки (правило `select_measure_columns` уже общее), но значение всегда
    было `None` (два места с явным перечислением полей: `queries.py::_batch_rows_statement`
    SELECT и `fetch_batch_rows` конструктор dict — оба пропускали новую меру). Исправлено в обоих
    местах + тесты на конкретное значение (не только на `None`/шапку) в `/batches/rows` и
    `/batches/export`; заодно поправлен тип `web/src/api.ts::MeasureCode`/`PlanRow`.
  - Н2 (must_fix): `specs/007-shablony-i-filtry/contracts/template-endpoint-v1.md` утверждал «не
    принимает `year`» и описывал блочную структуру листа «Плана выпуска» — оба утверждения
    опровергнуты кодом этого окна. Добавлено «Дополнение F11.1» тем же приёмом, что F9.2 уже
    использовала в этом файле.
  - Н3 (should_fix): у REQ-5 не было сквозного HTTP-теста (все прочие классы отказа `/load`
    проверяются параметризованным `REJECTED_CASES` с явной сверкой «0 строк / 0 записей журнала»)
    — добавлен случай `fineness-exceeds-mass` в тот же параметризованный набор.
  - Н4 (should_fix): единица `dict_plan_measure.unit` новой меры была `"г"`, у существующей массы
    — `"грамм"` — та же физическая единица двумя разными строками в одном столбце справочника.
    Исправлено на `"грамм"` (миграция + канон тестов) для внутренней согласованности — не новое
    решение владельца, а устранение случайной опечатки при первой реализации.
  - Н5 (косметика): устаревший комментарий в `tests/test_plan_output_template.py` («шапка
    месяцев» — блочный термин, для плоской формы неверен).
ИСПРАВЛЕНО ПО /speckit-review (PASS первым прогоном, docs/gates/014-review.md) — два nit, не
меняющие поведение:
  - `writer.py::_fineness_problems` докстринг называл проверку «межстрочной» — исправлено на
    «межмерная» (терминология, согласована с `measures.py`).
  - `test_planning_reconciliation.py` — `if row.mass_fine_g else ...` было ложно-falsy для
    `Decimal("0.00")` (не влияло на текущую фикстуру, но было хрупким) — заменено на `is not None`.
НЕ СДЕЛАНО:
  - Коммит и push — по явному запросу оператора (ещё не запрошен на момент записи).
ОТЛОЖЕНО: нет нового (сверх уже принятого в task-spec «Что точно не входит»: F11.2, формула по
  пробам, ретрофит идемпотентности /load, ретенция планового регистра, историческая поддержка
  блочных файлов — всё уже в docs/backlog.md по прежним решениям, не добавлено этим окном).
ОТКРЫТО: нет незакрытых находок — гейты ещё не запускались.
ДАЛЬШЕ: оба вердикта записаны и PASS (docs/gates/014-verify.md, docs/gates/014-review.md) на
  одном SHA (рабочее дерево до коммита). Осталось: коммит по запросу оператора (T048), затем MR
  открывает оператор (агенту недоступно). Планирующему чату сообщить ПРИ СДАЧЕ:
  1) два обнаруженных следствия из СДЕЛАНО выше (потеря агрегатной сверки /reconcile для годового
     «Плана выпуска», новый опциональный параметр `year` у /template) — мандат их не обсуждал;
  2) две should-fix находки verify, отправленные в docs/backlog.md (устаревшие комментарии
     «четыре меры» в 4 файлах — косметика, эффекта не измеряли).
ГРАБЛИ:
  - «План выпуска» — индикатор по умолчанию почти во ВСЕХ существующих HTTP/writer/reconciliation
    тестах плана выпуска (не только парсера) — смена его раскладки на плоскую ломает канон-фикстуру
    `annual_fixture_canon_cells()` везде, где она использовалась НЕЯВНО (без параметра indicator).
    Решение: тесты блочной/агрегатной МЕХАНИКИ (не специфичные для «Плана выпуска») repoint на
    indicator="План остатков" без изменения содержимого фикстуры; тесты, реально проверяющие
    «План выпуска», получают НОВУЮ плоскую фикстуру с тем же логическим содержимым (тот же
    результат payload, golden JSON не меняется по значениям — только по появлению mass_fine_g).
  - Операционные фикстуры с датой-в-ячейке (в отличие от блочной формы, где год был только
    параметром вызова) должны параметризоваться по `year`, иначе тесты, грузящие один и тот же
    файл под РАЗНЫМИ `year` (F8.2/F10 сценарии двух версий), падают на несовпадении года.
  - `_parse_operational` (блочная оперативная раскладка) стала НЕДОСТИЖИМЫМ кодом (единственный
    индикатор с оперативной раскладкой — «План выпуска» — перешёл на плоскую форму) — удалена
    целиком вместе с её эксклюзивными тестами/фикстурами, а не оставлена мёртвым кодом.
```

## Что проверить оператору/архитектору перед /speckit-verify

- Число 659/636 воспроизводится: `.venv/Scripts/python.exe -m pytest -q` даёт то же число на
  чистом чекауте с применённой миграцией `0008`.
- `mssql`-компиляция DDL (T044) была выполнена локальной компиляцией SQLAlchemy под
  `mssql.dialect()`, НЕ прогоном на реальном MS SQL — соответствует ограничению «докера нет»
  брифа; read-only канал `mssql` для проверки состояния БД после боевой загрузки — задача
  планирующего контура на приёмке, не этого окна.

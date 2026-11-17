# Заморозка и передача — фича `020` (F18: батч-основа версии плана в файле)

```text
БАЗА: c218e59 (записана первым действием окна; инкремент для гейтов — c218e59..HEAD)
ФАЗА: реализация, завершена
SHA: 0cc56fd — коммит реализации (инкремент для гейтов — c218e59..HEAD; за ним идёт
     технический коммит удаления случайного файла .git-commit-msg.txt, в диф не входит по существу)
ТЕСТЫ: .venv\Scripts\python.exe -m pytest -q -m "not slow" -> 860 passed / 0 skipped, 11 deselected
  SKIP: скипов нет. DESELECT — маркер slow, неизменен с 019: test_capture_load_volume ×7
        (parsing_throughput, weekly_capture_is_published_whole, all_rows_are_readable_back_in_order,
        interrupted_publication_at_volume_leaves_nothing, repeat_of_a_weekly_capture_is_cheap,
        + 2 под-параметризации — объёмные, параметризация 50000/150000), test_capture_purge_volume ×4.
  LINT: ruff check src tests migrations -> All checks passed
СОСТАВ ЧИСЛА: было 833 базы (заморозка 019) + 27 новых = 860.
  Новые поимённо (F18):
    tests/unit/test_planning_parser.py — класс TestBatchBasisLabel: 9
      (блочная потребляет метку не в skipped_preamble; плоская годовая читает; оперативная читает
      вместе с «На ДД.ММ»; подпись без числа — отказ; чужая строка до шапки — отказ; дубль метки —
      отказ; дубль «На ДД.ММ» — отказ; без метки capture_id=None ×2 раскладки)
    tests/unit/test_planning_template.py — 10 (round-trip с меткой ×4 показателя годовых;
      оперативный round-trip; позиция метки ×4 раскладок; без параметра строки нет)
    tests/unit/test_planning_export.py — 1 (столбец «Батч-основа» после «Версия», NULL=пусто)
    tests/unit/test_planning_writer.py — 1 (batch-dict несёт capture_id из метки, остальное = golden)
    tests/test_plan_output_template.py — 2 (HTTP: с параметром — строка+round-trip; без — нет строки)
    tests/test_plan_output_load.py — 4 (HTTP: позитив пишет load_batch.capture_id; регресс без
      метки — NULL; несуществующий слепок — 422 и регистр нетронут (0,0); пиннинг — версия
      закрепляет слепок: pinned_references + plan_for_grain(skip=PINNED))
  Существующие скорректированы под новую строку/столбец (не новые): round-trip-тесты шаблона
  (assert capture_id is None), test_plan_output_batches.py (сдвиг колонок на +1), golden
  write_payload_* (+ "capture_id": null).
СОСТАВ КОММИТА: src/app/planning/{template,export,layouts,parser,queries,models,writer}.py,
  src/app/routers/plan_output.py, tests/fixtures_planning.py (+with_basis_label),
  tests/golden/write_payload_{annual,operational}.json, tests/test_plan_output_load.py (+REQ-3/REQ-5),
  tests/test_plan_output_template.py, tests/test_plan_output_batches.py,
  tests/unit/test_planning_{parser,template,writer,export}.py,
  specs/001-registr-plan-vypuska/contracts/register-contract.md (v1.6.0),
  specs/001-registr-plan-vypuska/contracts/parsing-rules.md (§9-указатель),
  specs/011-raskladki-po-pokazatelyu/contracts/parsing-rules-multi-indicator.md (§7 PR-BASIS),
  specs/006-prosmotr-vygruzka-planov/contracts/batches-export-endpoint-v1.md (Дополнение F18),
  specs/007-shablony-i-filtry/contracts/template-endpoint-v1.md (Дополнение F18),
  docs/consumer-guide.md, docs/handoff/020-freeze.md
СДЕЛАНО: REQ-1..REQ-6 полностью:
  REQ-1 шаблон: capture_id (Query, опц.) -> служебная строка «Батч-основа: N» первой строкой
    (плоские — A1; блочные — B1, столбец A пуст); без параметра строки нет.
  REQ-2 выгрузка: столбец «Батч-основа» после «Версия»; значение load_batch.capture_id из join
    выборки (queries.fetch_batch_rows/_batch_rows_statement); NULL -> пустая ячейка.
  REQ-3 парсер: распознавание во всех трёх раскладках (обобщение _detect_optional_as_of ->
    _consume_leading_service_rows); опционально; валидация существования capture_batch до записи
    (queries.capture_exists) — несуществующий слепок -> 422, регистр нетронут (образец SC-002).
  REQ-4 writer: capture_id в BatchMeta, batch-dict, LoadResult и теле /load; golden обновлён.
  REQ-5 пиннинг: код ретенции не тронут; интеграционный тест — записанная версия закрепляет слепок
    (pinned_references + load_version_snapshots/_with_pinning + plan_for_grain skip=PINNED).
  REQ-6 контракты: см. решения открытых вопросов ниже; consumer-guide обновлён.
НЕ СДЕЛАНО: ничего из мандата. Вне мандата (по брифу): Ш6.2/окно 021, UI/SPA, миграции (их нет),
  SF-1/SF-2 бэклога.
ОТЛОЖЕНО: пусто — находок сверх мандата нет, backlog не пополнялся.
ОТКРЫТО: гейты verify + review не гонялись — запускает планирующий чат по этой заморозке.
ДАЛЬШЕ: гейты verify + review ([Δ]: write-payload и запись в БД; оба по таблице
  docs/process/risk-classification.md), инкремент c218e59..HEAD; после PASS — MR открывает оператор.
ГРАБЛИ:
  1) Правки предыдущего исполнителя не были прогнаны: один новый тест был красный
     (source_file «ФинПланГод26-по-слепку.xlsx» ≠ golden «ФинПланГод26.xlsx») + 6 ошибок ruff
     (несортированные импорты, дубль импорта, f-string без плейсхолдеров). Починено; вывод —
     незакоммиченное дерево не считается зелёным, пока не прогнано.
  2) SQLite-зелёность ≠ MS SQL: FK fk_load_batch_capture и поведение идентичности проверяются
     приёмкой на бою; гонка «capture_exists проверил — слепок удалили» закрыта FK, не проверкой.
  3) Строка метки в БЛОЧНОЙ раскладке обязана иметь пустой столбец A (как титульная строка
     показателя): строка с заполненным A разбирается как заголовок блока — метку в A парсер не
     найдёт никогда. Шаблон пишет её в B1.
РЕШЕНИЯ ОТКРЫТЫХ ВОПРОСОВ БРИФА (по рекомендациям, без /speckit-clarify — отклонений нет):
  1. Формат: служебная строка «Батч-основа: <capture_id>» над шапкой/блоком, единый паттерн
     layouts._BASIS_PATTERN (образец «На ДД.ММ»); в выгрузке — столбец.
  2. Плоские раскладки: строгое расширение — строка метки распознаётся и потребляется, ЛЮБАЯ иная
     строка до шапки -> отказ; подпись без числа меткой не является. Сверх брифа (решение окна,
     предыдущий исполнитель, оставлено): дубль метки и дубль «На ДД.ММ» -> отказ — метка
     закрепляет слепок ретенцией, молчаливый выбор «последняя выиграла» стоил бы оператору
     удаления слепка-основы; ранее повтор «На ДД.ММ» был физически невозможен (читалась ровно
     одна строка) — цикл служебных строк обязан ловить.
  3. Блочная: той же служебной строкой над первым блоком (B1, A пуст); потребляется в
     BatchMeta.capture_id, в skipped_preamble НЕ попадает (данные происхождения, не шум);
     титульная метка показателя — как была.
  4. Версии контрактов: register-contract v1.5.0 -> v1.6.0 (MINOR: схема не меняется, поле с
     v1.1.0; NULL-семантика прежняя); parsing-rules: PR-BASIS — §7 дельты 011 + §9-указатель
     канона; template-endpoint/batches-export — аддитивные «Дополнение F18» (в этих документах
     SemVer-таблицы нет, конвенция дополнений F9.2/F11.1); consumer-guide: версия v1.6.0 +
     семантика capture_id (было «программным путём, из Excel NULL» — устарело F18).
РАСХОЖДЕНИЯ БРИФ↔КОД: существенных нет. Неточности входа: в брифе аналогия «правило преамбулы
  PR-PREAMBLE» не имела готового правила PR-BASIS — правило добавлено в дельту 011 (§7), на него
  ссылаются код и контракты.
```

# Вердикт гейта — фича `017` «Приём зерна `balances`»

## Круг 1 — АКТУАЛЬНЫЙ ВЕРДИКТ

verdict: **PASS**
commit: `85258f4eec54b2613b7530fba811a953ecf6c87b`
base: `b34bcd468d08e1f7a50f2eb03f8f22c951d7131c`
предыдущий круг: нет (первый прогон)
gate: `/speckit-verify` → субагент `verifier` (GLM-5.3 · medium), **один** прогон, без перезапусков
run: 2026-11-13, область — инкремент `b34bcd4..85258f4`
вне предмета: нет
suite: 771 passed / 0 failed / 0 errors / 11 deselected — команда
`& .venv\Scripts\python.exe -m pytest -q`; линт: `ruff check src tests` — All checks passed;
точечно `pytest -q tests/test_migration_0011_capture_balances.py` — 20 passed

### Ограничения утверждения

- SQLite не воспроизводит MS SQL: DDL и текст CHECK проверены компиляцией под
  `mssql.dialect()` (тесты миграции), но прогон миграции на живом MS SQL (~185 тыс. строк,
  `WITH CHECK` замена CHECK) — за человеком, на копии `app_fin_plan_db`.
- 11 deselected — маркер `slow` (нагрузочные `test_capture_load_volume` ×7,
  `test_capture_purge_volume` ×4): вне прогона по умолчанию (`pyproject: addopts
  -m 'not slow'`); F17 объёмной механики не добавляет.
- Точечно, помимо полного прогона: миграционный тест (20), capture-наборы load/read/
  retention/schema/unit (265 при выборочной проверке verifier'ом).
- Живой прогон приёмки 135 соседей — не входил и не входит в этот гейт (планирующий чат
  после их повторного publish).

## must_fix

пусто

## deferred

- `specs/017-capture-balances-grain/tasks.md` (T001/T022) — число тестов не было вписано
  в tasks.md (SC-008) — should-fix verifier'а, устранено ДО записи вердикта: числа
  708/771/11 вписаны, поведение не менялось (докс-строки).
- Заметка живой приёмки (не дефект): ключ `mass_fine_g` в `meta.checksums` для balances
  даст 422 `checksum_mismatch` — ТЗ соседей §8.1 запрещает их проводу присылать его;
  передать соседям перед первым publish (входит в приёмку планирующего чата).
- `docs/backlog.md` (строка от planning-фазы): колонка `balances_limit` в
  `capture_purge_run` — журнал не несёт третий лимит (ограничение мандата, research.md §7).

## Правки после `PASS`

- Контракт-доки и отступы миграционного теста (S1/S2/N2 гейта review, волна после обоих
  PASS): `capture-read-endpoints.md` (восстановлено разорванное предложение),
  `capture-csv-format.md` §4 п.4 (фраза восстановлена, замечание о balances отдельно),
  `tests/test_migration_0011_capture_balances.py` (косметика отступов) — правки
  документации/формата, поведение не меняют; самотест `pytest -q` после правок — то же
  число 771 passed / 11 deselected. Подробно — `docs/gates/017-review.md`.

## Критерии приёмки из спеки

| Критерий | Итог | Чем подтверждён |
|---|---|---|
| SC-001 публикация balances по образцу соседей → accepted; повтор 200; другой отпечаток 409 | PASS | `test_capture_load::test_balances_capture_is_published/_repeat_is_idempotent/_other_fingerprint…` (мутации: чужой отпечаток, другие характеристики) |
| SC-002 детерминированные отказы (header_mismatch, row_invalid НЕ-пустой mass_fine_g, пустые обязательные, битые ссылки) + регистр нетронут | PASS | негативные тесты со снимком регистра до/после (`_registry_state`), включая мутации T015: убранная строка → row_count_mismatch, масса+1 → checksum_mismatch, заявленный ключ меры → checksum_mismatch, «Balances» → meta_invalid |
| SC-003 up-down-up; CHECK трёх зерн; откат с данными отказывает; DDL под mssql.dialect() | PASS | `test_migration_0011::test_migration_is_reversible`, `test_check_rejects_malformed_balances_rows` ×11, `test_check_keeps_previous_rules…`, `::test_downgrade_refuses…` ×2, `::test_*_compiles_under_mssql_dialect` (грабля IMAGE поймана и закрыта `with_variant`) |
| SC-004 существующие golden summary/detail зелёные без правок ожиданий | PASS | дифф не трогает 4 существующих эталона; полный прогон зелёный |
| SC-005 новый golden write-payload balances | PASS | `tests/golden/capture_write_payload_balances.json` из образца соседей; verifier сверил построчно refs/меры + ручной пересчёт 4.000/7.710/NULL |
| SC-006 чтение balances одним кодовым путём, NULL wh_type_rest, фильтр по зерну | PASS | `test_capture_read::test_balances_*` ×5, включая постраничный порядок и 422 на чужую версию с фильтром |
| SC-007 изоляция лимита, дефолт 6 из конфига, limits в плане/отчёте | PASS | `test_capture_retention::test_balances_*` ×4 (8 версий → 2 кандидата; override 7; 0 → 422; 6 при лимите 6 → покой) |
| SC-008 одно число в tasks/заморозке/вердиктах | PASS | 708 + 63 = 771 / 11 deselected — вписано во все три места (should-fix закрыт до вердикта) |

## Что перепроверить человек

1. Прогон миграции 0011 на копии `app_fin_plan_db` (MS SQL): `alter_column` ×3, замена
   CHECK `WITH CHECK` на живых строках, откат на чистой схеме.
2. Живая приёмка 135 после повторного publish соседей: их три критерия §3 ТЗ + наш
   регресс + проверка лимита ретенции; напомнить соседям — ключ `mass_fine_g` в
   checksums balances не присылать.

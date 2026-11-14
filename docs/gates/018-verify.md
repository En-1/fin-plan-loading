# Вердикт гейта — окно `018` «Пустой `wh_type` у `balances` → NULL» (фича `017`, F17.1)

> Гейт проверяет инкремент окна, не всю фичу. Основание — бриф
> `docs/task-specs/018-balances-wh-type-null.task-spec.md` (REQ-1..REQ-3); контекст —
> заморозка `docs/handoff/018-freeze.md`.

## Круг 1 — АКТУАЛЬНЫЙ ВЕРДИКТ

verdict: **PASS**
commit: `93ef4d47e6cf0e2e9af3b9bb509eb4ebb08afc55` (код — `552bb6d9ae813db3821b3938c50cd8484f39acb2`; `23ba7d5`/`93ef4d4` — докс-коммиты окна: старт/заморозка)
base: `a8f9e44f85d8d998d4b69e3ede5ba56b84f77728`
предыдущий круг: нет (первый прогон)
gate: `/speckit-verify` → субагент `verifier` (проверка исполнена самим гейтом независимо: субагент в гейте не порождается; разработчик гейтом не был), **один** прогон, без перезапусков
run: 2026-11-14, область — инкремент `a8f9e44..93ef4d4`
вне предмета: нет (все три коммита диапазона — предмет окна: старт, код, заморозка)
suite: 788 passed / 0 failed / 0 errors / 0 skipped / 11 deselected — команда
`.venv\Scripts\python.exe -m pytest -q`; линт: `.venv\Scripts\python.exe -m ruff check src tests` —
All checks passed; точечно: 8 passed (приём пустого `wh_type` + негатив >30 + регресс-публикации
balances/daily/weekly) и 16 collected (миграционный файл). Число совпадает с заморозкой дословно:
788 = 771 базы (`a8f9e44`) + 16 миграционных + 1 publish-позитив; замены негатив→позитив в
unit/schema-файлах счёт-нейтральны (−3 +3).

### Ограничения утверждения

- SQLite не воспроизводит MS SQL: DDL и текст CHECK миграции 0012 проверены компиляцией под
  `mssql.dialect()` (тесты миграции + независимая компиляция гейтом вне тестов); прогон миграции
  на живом MS SQL (~511 тыс. строк `capture_row`, замена CHECK `WITH CHECK`) — за человеком, на
  копии `app_fin_plan_db`.
- Независимая сверка литералов гейтом (одноранговая, вне тестов): `0011.CHECK_CONDITION ==
  0012.CHECK_CONDITION_PREVIOUS` — дословно; новый литерал == прежний минус `
  AND wh_type IS NOT NULL`; DDL `models.py` под mssql содержит новый литерал и НЕ содержит прежний.
- 11 deselected — маркер `slow` (подтверждено collect-only: `test_capture_load_volume` ×7,
  `test_capture_purge_volume` ×4), вне прогона по умолчанию (`pyproject: addopts -m 'not slow'`);
  F17.1 объёмной механики не добавляет.
- Живой повторный publish соседей (326 197 строк, из них 2 999 с пустым ТипСклад) — приёмка
  планирующего чата после деплоя; в гейт не входит и не входил.

### Трасса REQ → код → проверка

| REQ | Код (путь:строка) | Проверка (команда + результат) | Итог |
|---|---|---|---|
| REQ-1 валидатор: balances пустой `wh_type` → NULL (симметрично `wh_type_rest`); непустой — непустой ≤30 | `src/app/capture/csv_reader.py:152` (`REQUIRED_TEXT` без `wh_type`), `:163` (`NULLABLE_TEXT` = `{wh_type, wh_type_rest}`), `:510` (`_parse_text` → NULL), `:145` (лимит 30 сохранён) | `pytest -q tests/unit/test_capture_csv_reader.py::test_balances_wh_type_empty_cell_is_null_not_empty_string` — PASS (пусто → None, заполненные живы); `::test_balances_wh_type_over_limit_is_rejected[wh_type]` — PASS (31 символ → `row_invalid`); `tests/test_capture_load.py::test_balances_rows_with_empty_wh_type_are_published_as_null` — PASS (201/accepted, NULL в `capture_row`, чтение отдаёт `null`) | PASS |
| REQ-2 миграция 0012: ветка balances CHECK без `wh_type IS NOT NULL`; замена drop/create `WITH CHECK`; downgrade дословно прежний текст + guard; литералы models↔миграция; компиляция mssql.dialect(); up-down-up | `migrations/versions/0012_capture_balances_wh_type.py:45` (`CHECK_CONDITION`), `:62` (`CHECK_CONDITION_PREVIOUS`), `:84` (`_assert_no_null_wh_type` — отказ ДО DDL), `:103`/`:110` (`_replace_check`, `WITH CHECK ADD` для mssql, batch для SQLite), `:120`/`:124`; `src/db/models.py:765-766` (CHECK синхронен) | `pytest -q tests/test_migration_0012_capture_balances_wh_type.py` — 16 passed: `test_migration_is_reversible` (up-down-up), `test_check_literal_matches_models`, `test_downgrade_literal_is_verbatim_0011`, `test_check_condition_compiles_under_mssql_dialect`, `test_replacement_ddl_compiles_under_mssql_dialect`, `test_models_check_compiles_under_mssql_dialect`, `test_downgrade_refuses_when_null_wh_type_rows_exist`, `test_check_keeps_other_balances_rules`, `test_check_keeps_previous_rules_for_summary_and_detail`, `test_upgrade_accepts_null_wh_type_after_rejecting_it_before`, `test_0012_follows_0011`; плюс независимая сверка литералов гейтом — см. ограничения | PASS |
| REQ-3 контракт §3.5 → v1.2.1; SC-002 спеки 017 переформулирован как контрактная правка §13 | `specs/008-registr-zahvata-vyborki/contracts/capture-csv-format.md:3` (версия 1.2.1), `:12` (строка истории), `:173-176` (пункт `wh_type` в §3.5: «пусто = NULL по построению источника», симметрично `wh_type_rest`); `specs/017-capture-balances-grain/spec.md:186-189` (FR-002), `:206-210` (FR-006), `:259-262` (SC-002: «контрактная правка по §13, не ослабление негатив-набора») | Ревью текста дифа (как предписано брифом) — правки на месте, формулировки связывают изменение с §13 ТЗ соседей; тест-трасса не меняется: негатив >30 остаётся в наборе (`test_balances_wh_type_over_limit_is_rejected`), зелёный в полном прогоне | PASS |

Регресс сверх REQ: `git diff a8f9e44..HEAD --name-only -- tests/golden/` — изменён ТОЛЬКО
`capture_write_payload_balances.json` (пополнен 4-й строкой `wh_type: null`; ручной пересчёт
гейтом: 4.000 + 5.000 = 9.000, 7.710 + 0.780 = 8.490 — контрольные суммы golden верны);
golden'ы `summary`/`detail` не тронуты. Пустые обязательные поля у `summary`/`detail`
(`source_code`, `channel`, `analytic_group_code`) — по-прежнему `row_invalid`
(`test_bad_value_is_rejected_with_coordinates`, зелёный в прогоне). Уточнение: `wh_type` —
колонка ТОЛЬКО провода balances (в заголовках summary/detail её нет), поэтому «пустой `wh_type`
у summary/detail» как случай не существует; правка не могла затронуть чужие зерна — подтверждено
дифом (только `COLUMNS_BALANCES`-механика через `REQUIRED_TEXT`/`NULLABLE_TEXT`).

## must_fix

пусто

## deferred

- Исторические артефакты окна 017 (`data-model.md`, `quickstart.md` п.4, `tasks.md` — число 771
  его собственного прогона) описывают прежнюю политику `wh_type` — уже строкой в
  `docs/backlog.md` (коммит `552bb6d`): синхронизировать при следующем касании или оставить
  историей. Правка в этом окне запрещена циклом гейтов.
- Прогон миграции 0012 на копии `app_fin_plan_db` перед боем — за человеком (вне репозитория).

## Правки после `PASS`

пусто

## Критерии приёмки из спеки (в предмете окна)

| Критерий | Итог | Чем подтверждён |
|---|---|---|
| SC-002 (с поправкой F17.1): пустой `wh_type` у balances — ПРИЁМ как NULL; `wh_type` >30 — по-прежнему `row_invalid`; негатив-набор не ослаблен | PASS | `test_balances_rows_with_empty_wh_type_are_published_as_null` (201 → NULL в БД → `null` в чтении) + `test_balances_wh_type_over_limit_is_rejected[wh_type]` (>30 → `row_invalid`) + прежние негативы обязательных полей зелёные |
| SC-003 (распространён на миграцию 0012): up-down-up; CHECK принимает корректные формы трёх зерн, отвергает некорректные; откат с NULL-данными balances отказывает ДО схемы; компиляция под целевой диалект | PASS | `test_migration_is_reversible`, `test_check_keeps_other_balances_rules` (×параметры), `test_check_keeps_previous_rules_for_summary_and_detail`, `test_downgrade_refuses_when_null_wh_type_rows_exist`, `test_*_compiles_under_mssql_dialect` ×3 |
| SC-004: существующие golden `summary`/`detail` зелёные без правок ожиданий | PASS | диф трогает единственный golden — balances (расширение, не правка ожиданий); полный прогон зелёный |
| SC-005: golden write-payload balances зафиксирован (с кейсом пустого `wh_type`) и зелёный | PASS | `test_balances_write_payload_matches_golden` + ручной пересчёт сумм гейтом: 9.000 / 8.490 / NULL |
| SC-008: одно число в заморозке и вердиктах; `skip` названы поимённо | PASS | 788 passed / 11 deselected — одинаково в заморозке 018 и здесь; deselect поименован (slow: ×7 + ×4); `tasks.md` фичи 017 — журнал закрытого окна (771 на его SHA), расхождение осознанно и строкой в backlog |

SC-001/SC-006/SC-007 — вне предмета окна 018 (механика не менялась), покрыты зелёным полным
прогоном на базе 017.

## Что перепроверить человек

1. Прогон миграции 0012 на копии `app_fin_plan_db` (MS SQL): замена CHECK через `WITH CHECK` на
   ~511 тыс. строк (быстрое перезаписывание не требуется — CHECK по колонкам без LOB, но замер
   времени снять); downgrade-guard на живых NULL-строках (отказ ДО DDL, схема остаётся накатанной).
2. Живой повторный publish соседей (326 197 строк): 201/accepted, у 2 999 строк с пустым
   ТипСклад чтение отдаёт `null`; регресс остальных правил §13 и лимита ретенции — приёмка
   планирующего чата после деплоя.

## Наблюдательные скрипты (standards-hooks, CLI `--gate`)

- `task-spec-complete.mjs` — exit 0, вывод пуст.
- `process-set-budget.mjs` — exit 0, вывод пуст.
- `posttool-check.mjs` (по изменённым файлам) — exit 0, вывод пуст (конфиг
  `.agents/posttool-check.json` в проекте отсутствует — молчание норма).

Замечаний нет.

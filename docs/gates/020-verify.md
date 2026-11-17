# Вердикт гейта — окно `020` `verify`

> **Источник шаблона.** Оригинал — `standarts/templates/gate-verdict-template.md`; здесь заполненная
> рабочая копия. Правки в шаблон — отдельно от правок здесь.
> Файл живёт в `docs/gates/020-verify.md`, круги дописываются снизу, старый текст не переоткрывается.

## Круг `1` — 2026-11-18

verdict: **PASS**
commit: `0cc56fd` (код; HEAD на момент вердикта — `08e4cf2`, за ним только уборка случайного
`.git-commit-msg.txt` и SHA в заморозке)
base: `c218e59`
предыдущий круг: нет (круг 1)
gate: verify · субагент гейта (GLM, high), только чтение + этот вердикт-файл
run: 2026-11-18, инкремент — `c218e59..HEAD` по существу кода = `c218e59..0cc56fd` (в диапазон
входит и сам бриф `44a5fef` — это норма по брифу)
самотест преддверия: нет отдельного SHA — число взято прогоном гейта в том же venv, что и заморозка
(`.venv\Scripts\python.exe`; пины сверены с брифом: sqlalchemy 2.0.36, ruff 0.7.1, pytest 8.3.3,
alembic 1.13.3, greenlet 3.5.5)
suite: `860 passed / 0 failed / 0 errors / 0 skipped` — параметр `-m "not slow"`; `11 deselected`
(маркер slow, состав тот же, что в заморозках 019/020). Вместе с медленными — не гонялось
(объёмные 50000/150000; в гейтящий набор и в заморозку не входят). Число = заморозке: 833 базы
(заморозка 019) + 27 новых (F18, поимённо — ниже в трассе). LINT: `ruff check src tests migrations`
→ All checks passed.

### Ограничения подтверждения

- **MS SQL не проверялся**: прогоны на SQLite (венв CI). FK `fk_load_batch_capture` и поведение
  идентичности на боевой схеме — приёмка на бою, как записано в заморозке (ГРАБЛИ-2). Зелёный
  SQLite — не проверенное поведение (оговорено и брифом, и заморозкой).
- **Тесты `slow` (11) не гонялись** — маркер тот же, что в заморозках 019/020; deselected, не skip.
  Skip в прогоне — 0, в заморозке тоже: оговорка «skip назван» исполнена.
- **670 warnings** — деprecation-предупреждения `jose`/`datetime.utcnow`, существовали до
  инкремента, к F18 отношения не имеют, фейлов нет.
- Контракт-документы (REQ-6) проверены чтением против кода и тестов, автоматической сверки
  контрактов в проекте нет.

## must_fix

Нет.

## deferred

- **nit** — `src/app/routers/plan_output.py:117`: параметр `capture_id` шаблона объявлен без
  `ge=1`, при этом `template-endpoint-v1.md` описывает его как «целое, **положительное**».
  `capture_id=0` даёт файл, который на загрузке детерминированно уйдёт в 422 («слепок 0 не
  найден»), отрицательное — в 400 (нераспознанная строка до шапки: `\d+` минус не матчит).
  Требование не нарушено, поведение отказоустойчиво и одинаково; расхождение только между
  валидацией параметра и текстом контракта. Предложение — в `docs/backlog.md`, не работа этого
  окна (мандат закрыт; правка после PASS обнулила бы его дороже находки).

## Правки после `PASS`

Нет. Вердикт закоммичен без правок кода — гейт кода не трогает.

## Требования по предмету

| Требование | Итог | Чем подтверждено |
|---|---|---|
| REQ-1 шаблон: все три билдера выдают метку | PASS | Формат — `src/app/planning/layouts.py:52-74` (`_BASIS_PATTERN`, `format_basis_label`/`parse_basis_label`, единый для писателя и читателя). Блочная — `src/app/planning/template.py:55-61` (B1, столбец A пуст — иначе строка стала бы заголовком блока, ГРАБЛИ-3 заморозки); плоская годовая — `:104-106`; оперативная — `:128-130`; диспетчер `:145,181-192` прокидывает во все три. HTTP-параметр — `src/app/routers/plan_output.py:117-124,150`. Тесты: `tests/unit/test_planning_template.py::test_template_with_basis_label_round_trips_through_parser` ×4 показателя, `::test_operational_template_with_basis_label_round_trips`, `::test_basis_label_position_per_layout` ×4, `::test_template_without_capture_id_has_no_label_row`; HTTP `tests/test_plan_output_template.py::test_template_with_capture_id_carries_label_row` (строка A1 + round-trip), `::test_template_without_capture_id_has_no_label_row` (без параметра строки нет) |
| REQ-2 выгрузка: столбец метки рядом с «Версия», значения `load_batch.capture_id` | PASS | `src/app/planning/export.py:29` («Батч-основа» в `_FIXED_HEADERS` после «Версия»; `_LOADED_AT_COLUMN` сдвинут `:41`), `:120` — значение через `_cell_value` (`.get` → NULL = пустая ячейка, не 0). Выборка расширена: `src/app/planning/queries.py:364` (`_batch_rows_statement` + `LoadBatch.capture_id` из существующего join), `:457` (словарь `fetch_batch_rows`). Тесты: `tests/unit/test_planning_export.py::test_basis_column_sits_next_to_version_and_carries_capture_id` (заголовок + значение + NULL=пусто); регресс сдвига колонок — `tests/test_plan_output_batches.py::test_export_returns_full_set_regardless_of_pagination` (заголовок +1), `::test_export_loaded_at_is_date_only_with_explicit_format` (кол. 3), `::test_export_filters_match_rows_endpoint` (кол. 5), `::test_export_mixed_indicators_gets_all_five_measure_columns` (кол. 4) |
| REQ-3 парсер: распознавание везде, опционально, валидация слепка до записи, чужая преамбула → отказ | PASS | Обобщение `_detect_optional_as_of` → `_consume_leading_service_rows` (`src/app/planning/parser.py:503-565`): метка + «На ДД.ММ» (последняя — только оперативная, `allow_as_of`, прежняя семантика), дубль любой → отказ (`:539,551`), нераспознанная строка — кандидат шапки → отказ шапочными проверками (строгое расширение, открытый вопрос №2). Блочная — `:249-259` (метка из преамбулы потребляется, в `skipped_preamble` не попадает, дубль → отказ). Валидация до записи: `src/app/planning/queries.py:292-306` (`capture_exists`) + `src/app/routers/plan_output.py:221-234` — 422 до `write_plan_version`, регистр нетронут (SC-002). Тесты: unit `tests/unit/test_planning_parser.py::TestBatchBasisLabel` (9: блочная-потребление, плоская годовая, оперативная с «На ДД.ММ», подпись без числа → отказ, чужая строка → отказ, дубль метки → отказ, дубль «На ДД.ММ» → отказ, без метки ×2 = None); HTTP `tests/test_plan_output_load.py::test_load_with_basis_label_writes_capture_id` (201, БД), `::test_load_without_label_writes_null_capture_id` (NULL — регресс переходности), `::test_load_with_unknown_capture_label_rejected_and_register_untouched` (422, счётчики (0,0)) |
| REQ-4 writer: `capture_id` в batch-dict и `BatchMeta`, golden обновлён | PASS | `src/app/planning/models.py:63` (`BatchMeta.capture_id`), `src/app/planning/writer.py:426` (batch-dict), `:140,576` (`LoadResult` → тело `/load`), тело — `src/app/routers/plan_output.py:278`. Golden: `tests/golden/write_payload_annual.json` и `write_payload_operational.json` (+ `"capture_id": null`). Тесты: `tests/unit/test_planning_writer.py::test_write_payload_carries_capture_id_from_label` (метка 42 проходит разбор → batch-dict; обнуление метки = прежний golden, т.е. метка — единственная дельта); NULL-ветка — существующие golden-diff `test_write_payload_{annual,operational}_matches_golden` на обновлённых эталонах |
| REQ-5 пиннинг: версия с меткой закрепляет слепок | PASS | Код ретенции не тронут (диф `src/app/capture/` пуст — read-only брифа соблюдён). Тест `tests/test_plan_output_load.py::test_loaded_version_pins_capture_snapshot_for_retention`: до загрузки `pinned_references == {}`; после 201 — `{77: (load_batch_id,)}`; `load_version_snapshots("detail")` проходит `_with_pinning` (`src/app/capture/retention.py:183,224-248`), `plan_for_grain(limit=0)` оставляет слепок с `skip_reason == SKIP_REASON_PINNED` и `not resumed` — «не хранить ничего» не удаляет закреплённое |
| REQ-6 контракты с версиями + consumer-guide | PASS | `specs/001-…/register-contract.md` v1.5.0 → **v1.6.0** (§7: обоснование MINOR по собственной таблице §5 — схема не меняется, поле с v1.1.0, NULL-семантика прежняя; врезка «Обновлено v1.6.0» в истории v1.1.0). `specs/011-…/parsing-rules-multi-indicator.md` §7 — правило PR-BASIS (добавлено: в брифе аналогии не было, заморозка это расхождение фиксирует); `specs/001-…/parsing-rules.md` §9 — указатель. `specs/006-…/batches-export-endpoint-v1.md` и `specs/007-…/template-endpoint-v1.md` — аддитивные «Дополнение F18» (SemVer-таблиц в них нет, конвенция дополнений F9.2/F11.1 — сверено по текстам документов). `docs/consumer-guide.md`: версия → v1.6.0, семантика `capture_id` переписана (устаревшее «для загрузок из Excel — NULL» убрано) — сработавшее обещание обновления при MINOR исполнено |

### Критерии готовности брифа (чек-лист)

| Критерий | Итог |
|---|---|
| Самотест: 833 (019) + новые, состав поимённо, skip назван, deselect тот же | PASS — 860 = 833 + 27; новые: parser TestBatchBasisLabel 9 + template 10 + export 1 + writer 1 + HTTP template 2 + HTTP load 4 = 27, поимённо в заморозке и подтверждены дифом; skip 0; deselect slow 11 тот же |
| `ruff check src tests` чист | PASS (+ migrations, шире мандата — тоже чисто) |
| Golden обновлён и зелёный | PASS — оба файла +`"capture_id": null`, golden-diff зелёные |
| Round-trip во всех раскладках | PASS — 4 годовых показателя (блочные + плоские) + оперативная (unit), HTTP-шаблон → заполнение → парсер |
| Регресс переходности: файл без метки грузится как раньше | PASS — unit ×2 (`capture_id is None` + `rows`) и HTTP (NULL в БД, 201) |
| 422 на несуществующий слепок, регистр нетронут | PASS — счётчики (0,0) после отказа |
| Пиннинг интеграционным тестом | PASS — см. REQ-5 |
| Контракты с версиями, consumer-guide | PASS — см. REQ-6 |
| Заморозка: база первым действием, финализирована | PASS — `БАЗА: c218e59` первое поле; ТЕСТЫ/СОСТАВ ЧИСЛА/решения/ГРАБЛИ на месте |

### Решения открытых вопросов брифа

Все четыре — по рекомендациям (отклонений от рекомендаций нет). Единственное сверх-брифа —
«дубль метки и дубль „На ДД.ММ" → отказ»: заморозка обосновывает (метка закрепляет слепок
ретенцией — молчаливое «последняя выиграла» стоило бы оператору удаления слепка-основы; повтор
«На ДД.ММ» ранее был физически невозможен — цикл служебных строк обязан ловить). Покрыто тестом
`test_duplicated_label_is_rejected` + `test_duplicated_as_of_is_rejected` (unit) и НЕ ломает
регресс переходности — файлы без метки идут прежним путём (`test_no_label_keeps_capture_none` ×2,
HTTP NULL). Отклонение принято осознанно и зафиксировано — форма «допустимого отклонения» брифа
соблюдена.

### Зоны, объявленные вне мандата

`src/app/capture/`, `src/db/`, `migrations/`, `web/` — диф пуст; миграций нет (бриф: колонка
существует с F8.1). Границы соблюдены.

## Архив

(пусто — круг 1)

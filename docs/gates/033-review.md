# Вердикт гейта — фича `033` «отчётная пачка Э2-3 + UX-хвост приёмки 035/036»

> Канон — `standarts/templates/gate-verdict-template.md`; при расхождении главнее канон.

## Круг 1 — АКТУАЛЬНЫЙ ВЕРДИКТ

verdict: **FAIL** (BLOCK — одна must_fix, `[Δ]`; после волны правок нужен повторный verify, затем review круг 2)
commit: `ca8c056` (прогон — на рабочем дереве `bafbebf` = `ca8c056` + два docs-коммита: заморозка
`1d78364` и вердикт verify `bafbebf`; код идентичен `ca8c056`)
base: `13fbb78`
предыдущий круг: нет (круг 1)
gate: `Hermes inline-делегат code-reviewer · default (custom:aigw · glm-5.4@Finotdel2_GLM ·
reasoning_effort не задан)`. Маршрут `review` (glm-5.4 · high) в `config.yaml` есть, но вызов
`delegate_task` ушёл БЕЗ `option: review` (схема инструмента параметра `option` не несла) — в объекте
результата `route` отсутствует, есть только `model: glm-5.4@Finotdel2_GLM`. Роль —
`.agents/agents/code-reviewer.md` (тело после фронтматтера — контракт). Один прогон, без перезапусков;
делегат вернулся в ход (inline), 23 инструментальные вызова из 80, ~5 мин
run: `2026-12-22`, область — инкремент `13fbb78..ca8c056` (оба конца — SHA; 7 коммитов, 42 файла)
вне предмета: посторонних коммитов в диапазоне нет
suite: не гонялся — по мандату опора на вердикт verify круга 1 (`bafbebf`): `1106 passed / 0 failed /
0 errors / 0 skipped / 11 deselected`, ruff — All checks passed!, npm test 151/0, npm run build чист,
smoke 697/0, ui-check 63/0
линт и типы — те же числа verify (код с тех пор не менялся: `ca8c056..bafbebf` — только `docs/`)

Контроль оркестратора после возврата: `git status --porcelain` пуст, `git diff --stat` пуст, worktree
только main, stash пуст — проверяющий код не правил. Must_fix перепроверен оркестратором grep-ом по
`src/` и `web/src/`: `scrap_rates` в ответе `release_plan` нет, `web/src/plan/model.ts:329` — `scrapRates: {}`.

### Ограничения утверждения

- Ревью — чтение дифа и контекста; тесты, сборки, Docker не запускались (числа — из verify).
- Глубокая сверка расчёта не дублировалась (делал verifier); находки — по багам/безопасности/принципам.
- Гейт шёл не на маршруте `review` (см. `gate:`): уровень размышления — умолчание модели, не high.
- must_fix найдена ревью, а не verify: паритет-тесты кормят `computeAll` ставками фикстуры напрямую,
  поэтому «экран = запись» на живом снимке не проверялось. Для повторного verify — обязательный замер.
- `docs/calc-assumptions.md` отсутствует; `.specify/feature.json` → 019, не источник.

## must_fix

`web/src/plan/model.ts:329` — `scrapRates: {}` жёстко (комментарий «П.3: блок снимка; до него — пусто»):
ставки справочника «% планового брака» (REQ-3) на фронт не передаются. Сервер: `scrap_rates` читается
только в `src/app/planning/screen_version.py:586/:713` и `formulas.py`; роутер `planning_screen.py:981-994`
в ответ `release_plan` их не отдаёт; в `web/src/api.ts` типа `ReleasePlanSnapshot` поля нет. Эффект: на
живом экране и в предпросмотре «Записать» брак месяца as_of всегда = факт, прогноз в тултипе всегда 0,
ПВ/балансы/«Изм ПВ»/Δвып — по факту; серверный снимок сверки при записи — по max(факт, фактЗапуск × %).
Нарушение REQ-4 и инварианта «экран = запись» при любой заданной ставке. Фикс: (а)
`src/app/routers/planning_screen.py` — в ответ добавить `scrap_rates: dict[str, str]` (код группы →
строка Decimal); (б) `web/src/api.ts` — `scrap_rates: Record<string, string>`; (в) `model.ts` —
`scrapRates` из снимка; (г) `web/src/plan/mock.ts` — `scrap_rates: {}`; (д) тест `buildScreenModel` со
ставкой → `brak` = рабочее значение, `brakForecast ≠ 0`.

## should_fix

1. `src/app/routers/dictionaries.py:64-83` + `src/app/dictionaries_meta.py:118-123` — поле `rate`
   (тип `number`) не валидируется: уйдут «abc» (MS SQL → 500), отрицательная доля, `5` вместо `0.05`
   (ПВ в минус в golden-пути записи). Фикс: в `_clean_payload` для `number` — `Decimal(str(value))`
   (не-число → 422), `DictField.min_value/max_value`, для `rate` — 0..1; тест «abc»/−0.1/1.5 → 422.
2. `tests/` — нет серверного теста блока `basis_repro` в ответе `release_plan` (REQ-2; заморозка
   «ОТКРЫТО (1)», verify — deferred №1; замер вне репо `_scratch/gates/test_verify_033_basis_repro.py`
   A/B/C → 1 passed). Фикс: перенести в `tests/test_plan_versions.py` тремя сценариями.

В одну волну правок с must_fix (предметы одного класса — `[Δ]` запись/числа); should_fix №1 меняет
write-payload справочника → повторный verify обязателен.

## deferred

3. `src/app/planning/screen_version.py:792-875` — `basis_repro_sums` делает второй полный
   `load_operands` на каждый GET `release_plan` (удвоение тяжёлого чтения). F21 вне мандата →
   `docs/backlog.md`, «С измеренным эффектом»: «замер latency release_plan с basis_repro».

## nit

1. `web/src/plan/drafts.ts:21` — `parseNum` принимает только ASCII-минус (`^-?\d+`), а
   `dialogs.tsx:581` placeholder «…или −40 000» и тултипы печатают U+2212: скопированный символ даст
   «Введите число». Фикс: `s.replace(/[−–]/g, "-")` перед regex.
2. `web/src/plan/OutputTable.tsx:66-76/:228-245` и `web/src/plan/exportExcel.ts:371-381/:462-476` —
   `bpMap` и цикл «Итого» «Изм ПВ» продублированы. Фикс: `pvChangeTotal` в `formulas.ts` рядом с
   `pvChange`, вызвать из обоих мест.
3. `specs/019-declared-inputs/data-model.md:39` — литерал CHECK устарел (`mass_g > 0`, миграция 0018);
   `specs/*` исторические, не править — упомянуть в описании MR.

## Правки после `PASS`

пусто (вердикт FAIL).

## Что проверено и выглядит корректным

- Миграция `0022_dict_scrap_rate`: revision ≤ 32, follows 0021, CREATE/DROP без диалект-ветвления, FK
  `dict_analytic_group.code`, именованный UNIQUE, `Numeric(6,4)` — доля, сид пуст; downgrade — guard
  ДО DDL; литерал модели синхронен; `server_default=func.now()` компилируется под mssql тестом.
- Миграция `0023_declared_transfer_sign`: замена CHECK 0018 по имени (литерал 0018 сверен с `0018:62`
  дословно), MS SQL — `DROP CONSTRAINT` + `WITH CHECK ADD` (лежащие строки удовлетворяют), SQLite —
  batch; downgrade — guard по минус-переносам ДО DDL, возврат литерала 0018; `models.py:1107-1110`
  синхронен; между DROP и ADD вставок нет, UPDATE/REBUILD нет (грабля 10635 неприменима).
- `declared_inputs/models.py:286-294`: минус принят, ровно 0 и `-0.000` отвергнуты, корректировка 0
  валидна; `_parse_mass` знак не проверяет — правило на уровне строки.
- `formulas.py::working_brak` — три ветки от `as_of_month` слепка, `None` → консервативно факт; ПВ/
  балансы/`dir_calc` по рабочему значению; `release_output`/`release_orders` — края (пустое
  пересечение → None). `dir_calc` — детерминированная сортировка.
- `screen_version.py::load_operands`: скрытые группы отфильтрованы до `dir_pair_months` (тот же объём,
  что `HIDDEN_GROUPS` фронта); `basis_repro_sums` — `check_fresh=False` только на чтение, сентинел
  «basis-repro» тело не пишет.
- `routers/planning_screen.py:888-914`: `except DeclaredRejectedError` — ровно тип `load_capture`/
  `load_load_batch`/`_reject`; `log.warning` с id базиса; прочие исключения не глотаются; гард роутера
  не тронут.
- Паритет: фикстура 033 одна на pytest и node; `computeAll` — порт `compute_rollup`.
- Знаковый перенос на фронте: `buildTransferDraft`/`saveflow`/редактор/форма — 0 отбрасывается, минус
  жив; `signedG`; payload `"-12000.000"`.
- `OrdersTable.tsx` (rv/dv/dz, `CODE_TO_VITRINE`), `OutputTable.tsx` («Изм ПВ» через `pvChange`),
  `exportExcel.ts` (новые колонки, формат, принцип «что видно — то выгружается»), UX REQ-7 (max-content,
  точка у поля, значки, confirm «Согласовать», reset-модал, тултипы).
- Тесты не пустые — сверяют числа; фикстуры по канону 0016/0018.
- Безопасность: секретов/токенов/PII в дифе нет; инъекций нет; новые эндпоинты не открывались; П1–П6,
  V, VI соблюдены; запретные зоны (`writer.py`, fresh-семантика, `client_ref`) не тронуты.

## Оценка отступлений брифа (заморозка)

1. Миграция 0023 не называлась брифом — бриф дополнён до кода, необходимость доказана. Приемлемо.
2. «Расч. выпуск» в экспорте — внесено в бриф до кода, добавлено и протестировано. Приемлемо.
3. ui-check шаги REQ-5/REQ-7 не добавлялись — закрыто юнит-тестами. Приемлемо; живой взгляд владельца
   обязателен — первым делом тултип брака в месяце as_of (must_fix).
4. ФД Р-5 → знаковая величина — предписано брифом. Приемлемо.
5. Имя `dict_scrap_rate`, доля `Numeric(6,4)`, downgrade-защита — в допусках брифа. Приемлемо; доля без
   валидации диапазона — should_fix №1.

## Дальше по канону

FAIL → одна волна правок (must_fix + should_fix + nit по решению владельца) → заморозка → повторный
`verify` (правка `[Δ]`: ответ `release_plan`, write-payload справочника) → review круг 2. Предел — три
прогона.

## Архив

пусто (круг 1).

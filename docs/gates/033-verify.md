# Вердикт гейта — фича `033` «отчётная пачка Э2-3 + UX-хвост приёмки 035/036»

> Канон — `standarts/templates/gate-verdict-template.md`; при расхождении главнее канон.

## Круг 3 — АКТУАЛЬНЫЙ ВЕРДИКТ
verdict: **PASS**
commit: `62932d0` (последний код-коммит фичи — вторая волна правок, review к.2; прогон — на рабочем дереве `cd0d11b` = `62932d0` + два docs-only (`ea92fb3` заморозка + `docs/backlog.md` N1, `cd0d11b` заморозка); `git diff --stat 62932d0..HEAD -- src web tests migrations specs` — пусто)
base: `13fbb78`
предыдущий круг: verify к.2 **PASS** (`72e536d`, код `2511c60`); review к.2 **FAIL** (`546abe3`) → вторая волна `62932d0` (код+тесты+бриф S1, 5 файлов) + docs `ea92fb3`/`cd0d11b` (заморозка, backlog N1). Это третий прогон verify — последний по пределу трёх
gate: `Hermes inline-делегат verifier · review (custom:aigw · glm-5.4@Finotdel2_GLM · reasoning high)` — маршрут `option: review`, эффорт high (субагент наследует). Роль — `.agents/agents/verifier.md` (тело после фронтматтера — контракт). Один прогон, без перезапусков; делегат inline, 49 инструментальных вызовов (22 итерации, батчами) из 80, ~34 мин (в т.ч. фоновый полный pytest)
run: `2026-12-22`, область — инкремент `13fbb78..62932d0` (оба конца — SHA; 10 код/бриф-коммитов `0a42ae1 38beee4 e410f83 dae1ec2 1024a26 c4ab72f ca8c056 a3f95ff 2511c60 62932d0` + 9 docs-only `1d78364 bafbebf 5a81579 15eaf68 387891b 72e536d 546abe3 ea92fb3 cd0d11b`; 48 файлов, +4808/−198; своя копия дифа `_scratch/gates/v3_fin-plan-033.diff`, 6653 строк). Внимание — волна `2511c60..62932d0` (`_scratch/gates/v3_wave-62932d0.diff`, 855 строк, прочитана ЦЕЛИКОМ: 8 файлов, +641/−40 — 3 docs + 5 код/бриф); остальной инкремент — по адресам круга 2 (файлы с `2511c60` не менялись: `git diff --name-only 2511c60..62932d0` — 8 файлов) и точечным проверкам адресов
вне предмета: посторонних коммитов в диапазоне нет
suite: `env -u PYTHONPATH .venv/bin/python -m pytest -q -p no:cacheprovider` (полный прогон гейтом, фоном Popen → файл) → **1115 passed, 11 deselected, 1156 warnings in 1250.09s (0:20:50)** — 0 failed / 0 errors / 0 skipped; `11 deselected` — маркер slow. Состав числа — в (5)
`env -u PYTHONPATH .venv/bin/python -m ruff check --no-cache src tests` → All checks passed!; `pytest --collect-only -q` → `1115/1126 tests collected (11 deselected)`, 62 файла; `cd web; npm test` → tests 154 / pass 154 / fail 0 (3.57s); `cd web; npm run build` → tsc --noEmit чист, `✓ built in 18.35s` (rc=0); `node specs/023-e2-design/design/smoke.js` → `ok: 697  fail: 0`; `node specs/023-e2-design/design/ui-check.js` → `ui-runtime: 63 steps, fails: 0 , exit 0`. Точечный: `pytest tests/test_planning_formulas_033.py` → 3 passed

Хуки `--gate` (CLI, позиционные аргументы): `task-spec-complete.mjs --gate <cwd> docs/task-specs/033-report-pack-ux-wave.task-spec.md` — **rc=0, вывод 0 байт** (дважды; should_fix review к.2 закрыт — литерал `{}` заменён словами, `task-spec.md:170-171`); `process-set-budget.mjs --gate <cwd>` — rc=0, пусто; `posttool-check.mjs --gate <cwd> <файл>` по всем 48 файлам инкремента — rc=0, пусто на каждом.

Контроль состояния репо после гейта: `git status --porcelain` пуст (в т.ч. `--ignored` по `src`, `web/src`, `tests` — `__pycache__`/`.pytest_cache` не созданы: `PYTHONDONTWRITEBYTECODE=1`, `-p no:cacheprovider`), HEAD `cd0d11b`, `git worktree list` — только main, `git stash list` пуст, `git diff --stat 62932d0..HEAD -- src web tests migrations specs` пуст. Правок в репо нет. Логи: `_scratch/gates/v3_pytest-full.log`, `v3_ruff.log`, `v3_collect-only.log`, `v3_npm-test.log`, `v3_npm-build.log`, `v3_smoke.log`, `v3_ui-check.log`, `v3_hook_*.log`, `v3_parity_*.{json,log}`, `v3_*_screen_eq_write.*`, `v3_compare.py`.

Контроль оркестратора после возврата: `git status --porcelain` пуст, worktree только main, stash пуст,
`git diff --stat 62932d0..HEAD -- src web tests migrations specs` пуст. Перепроверено по логам/артефактам
гейта: pytest `1115 passed, 11 deselected` (`v3_pytest-full.log`), npm 154/0, build built, ruff All checks
passed, smoke 697/0, ui-check 63/0, `task-spec-complete` — 0 байт; `v3_parity_report.json` — pairs 94800,
mismatches 0, старая формула 4648 (4.90 %); три мира `v3_{round,dr1,dr2}_screen_eq_write.compare.json` —
numeric 101 / mismatches 0 в каждом; код фикса — чтением `formulas.ts:302-318`.

### Ограничения утверждения

- **Среда:** Linux / Python 3.13.5 (`.venv`) / Node v26.12.1; `env -u PYTHONPATH`. Хост под нагрузкой: полный pytest шёл фоном параллельно с npm/пробами.
- `deselect 11` — маркер `slow` (`addopts = -m 'not slow'`), состав неизменен с 029 (живая БД не поднимается); `skip` — 0.
- SQLite ≠ MS SQL: миграционные тесты 0022/0023 компилировали DDL под mssql, не исполняли на MS SQL. CI-контур/Docker не гнался (запрещено мандатом; Docker недоступен).
- REQ-7 [=] визуально не проверялся (код волной не тронут; tsc + юнит-тесты + чтение).
- «Экран = запись» — скриптами вне репо на in-memory SQLite мира `tests/test_plan_versions.py::world` (для dr-миров — та же фикстура с подменёнными `CAPTURE_ROWS`, только массы ФактПлан/ФактБрак января), не на живом экране и не на MS SQL. Ставки в `computeAll` не подставлялись — `scrapRates` из `snapshot.scrap_rates` провода.
- Паритет округления — на продуктовых `working_brak` (Decimal) и `workingBrak` (double): сравнение строк `str(Decimal.quantize(0.01))` ↔ `toFixed(2)`; дополнительно точное равенство float `Number(строка сервера) === forecast` на явных парах.
- `.specify/feature.json` не читался (по мандату); `docs/calc-assumptions.md` в репозитории отсутствует — сверять нечего.
- Дисциплина чтения: файлы репо — только `read_file`/`search_files`; shell — запуск проверок/скриптов, своя копия дифа в `_scratch` и счётчики по `git show` (числа `def test_`/`test(`, структурное сравнение фикстуры 2511c60→62932d0 — в контекст попадали только результаты).

## must_fix

пусто.

**Закрытие must_fix review к.2 (двойное округление прогноза брака) — подтверждено кодом, прогонами и замерами:**
- Код: `web/src/plan/formulas.ts:311-314` — `Zi = Math.round((zap ?? 0)*1000)`, `Ri = Math.round(rate*10000)`, `P = Zi*Ri` (1e-7), `forecast = Math.floor((P + 50000)/100000)/100`; `r2` из прогноза убран; докстринг `:291-301` (почему); `dir_calc` (`:492`) идёт через ту же функцию. Сервер `src/app/planning/formulas.py:37-40` (`r2` = одиночное `floor(x*100+0.5)/100`), `:276` — не менялся (эталон). `zap = null → 0` (`(zap ?? 0)`) — как прежде; ветки «закрыт»/«будущий» (`:309/:317`) не тронуты.
- Замер (1) ниже: 94 800 пар — 0 расхождений; явные пары — равны; старая формула на той же сетке — 4 648 расхождений (4.90 %), т.е. сетка чувствительна к дефекту.
- Замер (2) ниже: «экран = запись» на трёх мирах, включая окно двойного округления 0.1000 × 1.249 → 0.12 (ПВ 6.13) и 0.1000 × 12.349 → 1.23 (ПВ 16.12) — сервер = фронт = записанный план.
- TDD: красный ДО фикса — `_scratch/gates/f2_red.log`: 6 tests / 3 fail (округление `:149` — actual 0.13 / expected 0.12; dirCalc «ТестОкр1» 0.13 ≠ 0.12; releaseOutput «ТестОкр1» 1.12 ≠ 1.13). Зелёный после — npm 154/0, pytest 1115/0.

## should_fix

пусто. should_fix review к.2 (литерал `{}` в брифе) — закрыт: `docs/task-specs/033-report-pack-ux-wave.task-spec.md:170-171` («было жёстко пустым словарём»), хук `task-spec-complete --gate` — rc=0, вывод пуст. Смысл не изменён.

## deferred

Неблокирующее; строки в [docs/backlog.md](../backlog.md) этим вердиктом НЕ вписываются.

1. **F21** (D1 заморозки, в бэклоге «С измеренным эффектом»): `basis_repro_sums` делает второй `load_operands` на каждый GET `release_plan` (`screen_version.py:740/:814`). Перенос.
2. **Env-зависимости, pre-existing (база 13fbb78):** `requirements-dev.txt` без `greenlet` (в venv 3.5.6); полный pytest требует собранного `web/dist`. Перенос.
3. **REQ-7, прототип:** шаги ui-check/smoke для новых колонок и UX не добавлялись (отступление №3 заморозки; 697/63 без прироста). Перенос.
4. **Наблюдение (pre-existing):** режим «— новая» отдаёт пустые `declared_current`/`transfers` (design 035 «чистый старт»). Перенос.
5. **Nit review к.2 №2-№4 и nit к.1 №3** (min/max поля в `/meta` и на инпуте; масштаб `rate` — `0.12345`/`1e-07` проходят 0..1; наблюдение про tsconfig и `*.test.ts`; литерал CHECK в `specs/019` — исторический, упомянуть в MR) — вне мандата второй волны (заморозка: «НЕ СДЕЛАНО … остаток — решение оркестратора одной пачкой»). Не делались; решение о переносе в backlog — за оркестратором/владельцем. Не блокирует: числа в `Numeric(6,4)` на MS SQL округлятся СУБД, прогноз считается от `Decimal` колонки.

Обязан перепроверить человек (human_recheck): (1) накат миграций 0022 (`dict_scrap_rate`, сид пуст) и 0023 (`CHECK → ck_declared_input_row_mass_signed`, `WITH CHECK ADD`) на копии `app_fin_plan_db` (MS SQL) + откаты; (2) живой взгляд на экран: **тултип брака в месяце as_of со ставкой — в т.ч. пара окна двойного округления (запуск 1.249, доля 0.1000 → «факт … · прогноз 0.12», ПВ 6.13 в мире замера) и записанная версия совпадает с экраном**; ввод доли 0.05 на экране справочника (0..1 → 422); Δвып/Δзак, «Изм ПВ», экспорт Excel, UX-правки REQ-7; (3) CI-контур — в пайплайне.

## Правки после `PASS`

пусто.

## Трасса REQ (бриф `docs/task-specs/033-report-pack-ux-wave.task-spec.md` + дополнение `:167-178`; ФД 023 §4, Р-5)

Адреса — рабочее дерево `cd0d11b` (код = `62932d0`). «СДВИГ» — адрес изменился относительно круга 2 (только файлы волны: `formulas.ts` +14 строки после `:300`, `rollupParity33.test.ts` +24 после `:148`, `test_planning_formulas_033.py` +29 после `:159`); остальные файлы с `2511c60` байт-в-байт те же — адреса круга 2 перепроверены точечно.

| REQ | Код (`путь:строка`) | Проверка (команда + результат) | Итог |
|---|---|---|---|
| REQ-1 [Δ] «Расчётный выпуск» по направлению | `src/app/planning/formulas.py:332` (`compute_rollup`, `dir_calc` с `:423`), `:515` (`release_output`); фронт `web/src/plan/formulas.ts:559` (`releaseOutput` — **СДВИГ** с `:545`), `OrdersTable.tsx:208/:212` | `test_server_rollup_033_fixture` (`tests/test_planning_formulas_033.py:190` — **СДВИГ** с `:161`): фикстура 033 → ВЭД 28.00 / Выставка 27.00 / Розница 37.00 + новые «ТестОкр1» 1.13 / «ТестОкр2» 11.12, `release_orders` +0.00/0.00 — 3 passed; npm `rollupParity33.test.ts:231` (`releaseOutput`, **СДВИГ** с `:207`), `:199` (dirCalc, **СДВИГ** с `:175`); замер гейта: `basis_repro` живых миров — ВЭД pv/pn 250.00/200.00 (round), 81.13/200.00 (dr1), 91.12/200.00 (dr2), Розница 0.00/10.00 | PASS |
| REQ-2 [Δ] Δвыпуска через воспроизведение базиса | `src/app/planning/screen_version.py:737` (`REPRO_CLIENT_REF = "basis-repro"`), `:740` (`basis_repro_sums`), `:814` (`compute_rollup(load_operands(…, check_fresh=False))`); `src/app/routers/planning_screen.py:889-908` (блок, `log.warning` → None), `:1006` (ключ); фронт `OrdersTable.tsx:128/:208/:212`, `formulas.ts:582` (`releaseOrders` — **СДВИГ** с `:568`) | `tests/test_plan_versions.py:538/:549/:584` (A/B/C) — в 1115; `rollupParity33.test.ts:245` (**СДВИГ** с `:221`); на проводе живых миров `basis_repro` присутствует (три значения выше = ручной расчёт: dr1 = 0 + (1.13+30+10) + 40 = 81.13) | PASS |
| REQ-3 [Δ] справочник «% планового брака» | `src/db/models.py:300-320`; `migrations/versions/0022_dict_scrap_rate.py:42-43`, `:99`; `src/app/dictionaries_meta.py:112`, `:131`, `:34-35`, `:135-136`; провод `src/app/routers/dictionaries.py:38`, `:105-108`; чтение `screen_version.py:587` (select — как в `:958` роутера), `:713`; ответ `planning_screen.py:113`, `:954-958`, `:996`; фронт `web/src/api.ts:593`, `model.ts:331-332`, `mock.ts:401` | `test_migration_0022_*` (9); `test_dictionaries.py` 18 собрано (база 11); `test_plan_versions.py:466/:487/:506`; на проводе живых миров: `scrap_rates = {"00001": "0.1500"}` / `{"00001": "0.1000"}` (строка, масштаб колонки) | PASS |
| REQ-4 [Δ] брак — рабочее значение | `src/app/planning/formulas.py:252` (`working_brak`: `:273` закрыт → факт, `:275-277` as_of → max, прогноз `r2(zap*rate)`), `:387-389/:446-449`; `screen_version.py:710` (`as_of_month`), `:713`; фронт `formulas.ts:302` (`workingBrak` — **СДВИГ** с `:291`; прогноз `:311-314` — НОВ, целочисленный), `:431` (**СДВИГ** с `:417`), `:492` (**СДВИГ** с `:478`) (`input.scrapRates?.[group] ?? 0`); `model.ts:331`; **НОВ** `tests/test_planning_formulas_033.py:161` (`test_working_brak_forecast_rounding_parity` — эталон, 6 пар + null), `rollupParity33.test.ts:149` (тот же набор, НОВ), фикстура `tests/golden/screen_rollup_033_fixture.json` (`scrap_rates` 00003/00004 = 0.1000, `dir_groups` «ТестОкр1» 1.249 / «ТестОкр2» 12.349, `dir_calc` 0.12/1.23) | `test_planning_formulas_033.py:111` (7 случаев), `:161` (эталон), `:190` (фикстура) — 3 passed; `rollupParity33.test.ts:132/:149/:173` (**СДВИГ** computeAll-групп: `:149` → `:173`); `model.test.ts:265`; **замеры (1) и (2)** — 94 800 пар / три мира: 0 расхождений | PASS |
| REQ-5 [Δ] «Изм ПВ» | `web/src/plan/formulas.ts:605` (`pvChange` — **СДВИГ** с `:591`), `OutputTable.tsx:356` (вызов), `:164/:397`; экспорт `exportExcel.ts:366/:421/:462`; волной не тронуты | `formulas.test.ts:543`, `exportExcel.test.ts:316/:334` — в npm 154/0 | PASS |
| REQ-6 [Δ] перенос со знаком | сервер `src/app/declared_inputs/models.py:222` (`parse_declared_body`), `:290` (`mass_g == 0` → отказ, минус допускается); СУБД `migrations/versions/0023_declared_transfer_sign.py:53-54`, `:66-67`, `:97`, `:109`; литерал `src/db/models.py:1108-1109`; фронт `formulas.ts:640` (`buildTransferDraft` — **СДВИГ** с `:626`), `:645` (`mass === 0 → null` — **СДВИГ** с `:631`), `saveflow.ts:416`, `InputCells.tsx:236` (`signedG`); nit `drafts.ts:23` | `test_declared_inputs_write.py:321/:350`, `test_migration_0023_*` (9), `test_migration_0018_*` (9); npm `formulas.test.ts:401`, `saveflow.test.ts:263`, `drafts.test.ts:52` | PASS |
| REQ-7 [=] UX-косметика | (а) `Toolbar.tsx:182/:206/:260`; (б) `Toolbar.tsx:194/:218`, `:133`; (в) `Toolbar.tsx:371`, `:415`; (г) `PlanOutputPage.tsx:1523-1530`; (д) тултипы `SaveDialogs.tsx` и др.; (е) `exportExcel.ts:199-203`, `:394`. Волной не тронуты | `npm run build` → tsc чист, vite 18.35s; `npm test` 154/0 (`toolbarOptions.test.ts:125`, `exportExcel.test.ts:277/:302/:316/:334`). Визуальная часть — human_recheck | PASS |
| REQ-8 числа | `docs/handoff/033-freeze.md` | Шесть команд прогнаны гейтом, числа = заморозке (таблица ниже); deselect 11 назван; состав 1115 = 1106 + 8 + 1 и npm 154 = 151 + 2 + 1 доказан по файлам | PASS |

## Обязательные замеры

### (1) Паритет округления прогноза «фронт = сервер» на продуктовых функциях

Скрипты вне репо: `v3_probe_parity.py` (`.venv`, импорт `app.planning.formulas.working_brak` — продукт), `v3_probe_parity.mts` (node, импорт `web/src/plan/formulas.ts::workingBrak` — продукт), сетка одна на обе стороны — `v3_parity_grid.json` (строки Decimal → `Decimal(str)` на сервере, `Number(str)` на фронте — как парсинг провода), результаты `v3_parity_server.json` / `v3_parity_front.json`, отчёт `v3_parity_report.json`. Контроль чувствительности — `v3_probe_old_front.mts` (прежнее выражение `r2(zap*rate)` на продуктовом `r2`, `formulas.ts:16-19`, не менялся).

| Секция сетки | Пар | Расхождений |
|---|---|---|
| A. мандат: ставки 0.01…0.30 (шаг 0.01) × запуски 3 знака (2500 на ставку) | 75 000 | **0** |
| B. ставки 4 знака (`Numeric(6,4)`: 0.0123/0.0456/0.0789/0.1235/0.2345/0.2999/0.1000/0.0001) × 1500 запусков | 12 000 | **0** |
| C. крупные запуски (1000.001…≈927 000, 3 знака; контроль `P < 2^53`) × 6 ставок | 1 800 | **0** |
| D. плотный проход окна x.xx45…x.xx4999: запуск 1.000…2.999 (шаг 0.001) × 0.10/0.20/0.30 | 6 000 | **0** |
| **Итого** | **94 800** | **0** |

Явные пары (сервер `working_brak` / фронт `workingBrak`, рабочий = прогноз, факт 0): 1.249 × 0.1000 → **0.12 / 0.12** (точное произведение 0.1249); 12.349 × 0.1000 → **1.23 / 1.23** (1.2349); 200 × 0.1500 → **30.00 / 30.00**; 30 × 0.1000 → 3.00 / 3.00; 100 × 0.1235 → **12.35 / 12.35** (половинка — вверх); 1000.001 × 0.0300 → **30.00 / 30.00** (30.00003). На всех шати `Number(строка сервера) === forecast` (точное равенство double). Ветки «закрыт» → `{20, null}`, «будущий» → `{0, null}` — как прежде.
**Контроль чувствительности:** прежняя формула `r2(zap·rate)` на той же сетке → **4 648 из 94 800 = 4.90 %** расхождений (пример: 3.454×0.01 → 0.04 против 0.03; 1.249×0.1 → 0.13; 12.349×0.1 → 1.24) — сетка дефект ловит, фикс его закрывает.

### (2) «Экран = запись» на живом снимке — три мира

Скрипты вне репо: `v3_screen_eq_write.py` (pytest `-c pyproject.toml --rootdir=. -p no:cacheprovider`, фикстуры `tests/conftest.py` + мир `tests/test_plan_versions.py::world`; для dr-миров — та же фикстура с подменёнными `CAPTURE_ROWS`, меняются ТОЛЬКО массы ФактПлан/ФактБрак января), `v3_screen_eq_write.mts` (node, импорт продуктовых `model.ts::buildScreenModel` и `formulas.ts::computeAll`), `v3_compare.py`; артефакты `v3_{round,dr1,dr2}_{snapshot,server_side,front_side}.json`, `v3_*_screen_eq_write.compare.json`, логи `v3_*_screen_eq_write.{pytest,node}.log`, `v3_*_compare.log`. Каждый мир: `1 passed` (3.15s / 3.46s / 3.08s), node rc=0.

Постановка та же, что в круге 2: справочник `00001 = ставка` → POST версии с входами corr+trf (locks [F,T,T], ost_assign 2027-01-01) → план «Итого» из БД → GET release-plan (окно дек–фев, as_of слепка 2027-01-15) → `buildScreenModel(снимок)` (`scrapRates` из `snapshot.scrap_rates`) → `computeAll` → `load_operands(тело)` → `compute_rollup`. В dr-мирах факт брака января меньше прогноза (0.10 и 1.00), чтобы ставка решала.

| Что | round: 0.15 × 200 (круглая) | dr1: 0.1000 × 1.249 (окно) | dr2: 0.1000 × 12.349 (окно) |
|---|---|---|---|
| провод `scrap_rates` / фронт `scrapRates` | `{"00001": "0.1500"}` / `{00001: 0.15}` | `{"00001": "0.1000"}` / `{00001: 0.1}` | `{"00001": "0.1000"}` / `{00001: 0.1}` |
| ПВ 00001 дек / янв / фев — сервер = фронт = **запись** | 0.00 / **175.00** / 65.00 | 0.00 / **6.13** / 65.00 | 0.00 / **16.12** / 65.00 |
| ПВ 00002 янв (запись) | −10.00 | −10.00 | −10.00 |
| брак 00001 янв (рабочий · факт · прогноз) — обе стороны | 30.00 · 20.00 · 30.00 | **0.12 · 0.10 · 0.12** | **1.23 · 1.00 · 1.23** |
| dir_calc ВЭД янв (zap, brak, прогноз) — обе стороны | 200.00, 30.00, 30.00 | 1.25, **0.12**, 0.12 | 12.35, **1.23**, 1.23 |
| `basis_repro` ВЭД pv/pn (ручной: ПВ базиса без входов) | 250.00 / 200.00 | 81.13 / 200.00 | 91.12 / 200.00 |
| числовых сравнений / расхождений | 101 / **0** | 101 / **0** | 101 / **0** |
| контроль без ставки: ПВ 00001 янв (сервер = фронт), меняется индекс | 185.00, [1] | 6.15, [1] | 16.35, [1] |

Ручной пересчёт: round — 200×0.15 = 30 > 20 → брак 30, zmb 170, ПВ = 170 + 30 (ост) + 0 (ez) − 25 (перенос) = **175**. dr1 — 1.249×0.1 = 0.1249 → `floor(12.49+0.5)/100` = **0.12** > факт 0.10; zmb 1.129 → 1.13; ПВ = 1.13 + 30 + 0 − 25 = **6.13** (прежний фронт: 0.13 → 1.12 → 6.12 — замер это видит). dr2 — 1.2349 → **1.23** > 1.00; zmb 11.119 → 11.12; ПВ = 11.12 + 30 − 25 = **16.12** (прежде 16.11).
Отличия только в составе ключей, не в числах (как в круге 2): сервер ключует направление кодом `ВЭД`, фронт — именем витрины `Клиенты ВЭД` (сверено по синонимам `snapshot.directions` — значения равны); фронт держит все группы справочника — 6 групп без данных с полями `0.00`/`null`. Балансы b1/b2/d1/d2 по трём месяцам — равны на обеих сторонах во всех мирах (напр., dr1: 110/0/—/—; 40/−3.87/−70/−3.87; 40/65/0/68.87).
Вывод: ставка с провода доходит до экрана; в месяце as_of рабочее значение брака, ПВ, балансы и свёртка экрана равны серверной свёртке и фактически записанному плану — на круглой ставке и в окне двойного округления (1.249 и 12.349). Инвариант «экран = запись» держится.

### (3) Тесты волны

- Красный ДО фикса — `_scratch/gates/f2_red.log` (делегат-исполнитель, `node --test` до правки `formulas.ts`): **6 tests / 3 fail** — новый тест округления (`rollupParity33.test.ts:149`, actual 0.13 / expected 0.12), dirCalc «ТестОкр1» (0.13 ≠ 0.12), releaseOutput «ТестОкр1» (1.12 ≠ 1.13). Три падения = ровно те, что предсказывает дефект.
- Фикстура 033 (`tests/golden/screen_rollup_033_fixture.json`), структурное сравнение `2511c60 → 62932d0` (json→json): изменён только `comment`; добавлены `scrap_rates.00003/.00004` (= «0.1000»), `dir_groups[+2 suffix]`, `expected.dir_calc[+2 suffix]`, `expected.release[+2 suffix]`, `expected.release_orders[+2 suffix]` — префиксы всех массивов неизменны, удалений нет → ожидания старых записей (ВЭД/Выставка/Розница, группы 00001/00002, балансы) не сдвинуты. Пары «ТестОкр1»/«ТестОкр2» — только в `dir_groups`/`dir_calc`/`release`/`release_orders`, в группах и балансах не участвуют.
- Серверный эталон `test_working_brak_forecast_rounding_parity` (`tests/test_planning_formulas_033.py:161`) — зелёный; `test_server_rollup_033_fixture` (`:190`) сверяет расширенную фикстуру целиком (старые + новые ожидания) — зелёный; файл целиком `3 passed` (и в полном прогоне).

### (4) should_fix и nit

- `task-spec-complete.mjs --gate <cwd> <бриф>` → rc=0, stdout 0 байт, stderr 0 байт (дважды). should_fix закрыт.
- nit N1 — `docs/backlog.md:51` («Косметика»): дубль «Итого» «Изм ПВ» (`OutputTable.tsx:228-245` / `exportExcel.ts:462-476`, кандидат `pvChangeTotal`), ссылка на `pvChange (:605)` — уже с учётом сдвига. Внесён docs-коммитом `ea92fb3` (HEAD `cd0d11b`).

### (5) Состав чисел

pytest `--collect-only -q`: `1115/1126 tests collected (11 deselected)`, 62 файла. Прирост к базе `13fbb78` (1083): `test_dictionaries.py` 11 → 18 (+7 = +2 круг 1, +5 волна 1), `test_plan_versions.py` 31 → 35 (+4 = +1, +3), `test_planning_formulas_033.py` — → 3 (+2 круг 1, **+1 волна 2**: `test_working_brak_forecast_rounding_parity`), `test_migration_0022_*` — → 9, `test_migration_0023_*` — → 9, `test_declared_inputs_write.py` 42 → 42 (переименование на месте), `test_migration_0018_*` 9 → 9. **1115 = 1083 + 23 + 8 + 1 = 1106 + 8 + 1**, удалений нет.
npm (`test(` по файлам, база → 2511c60 → 62932d0): всего 139 → 153 → **154**; `rollupParity33.test.ts` 0 → 5 → **6** (+1 волна 2, `:149`); прочие файлы волны 2 не менялись (круг 1: exportExcel 15→19, formulas 20→22, saveflow 40→41, rollupParity33 +5; волна 1: model 8→9, drafts 12→13). **154 = 151 + 2 + 1**.

### (6) Запретные зоны инкрементом не тронуты

По `git diff --name-only 13fbb78..62932d0` (48 файлов) и своей копии дифа:
- **`src/app/declared_inputs/writer.py`** (fresh-семантика 036, write-путь) — в списке НЕТ (5 совпадений «writer.py» в дифе — только текст вердиктов docs).
- **fresh-семантика:** `check_fresh_capture(` — 0 строк в дифе; блок `screen_version.py:597-607` не тронут; `check_fresh=False` в файле: база 2 → HEAD 4 (новые — докстринг `:529` и чтение в `basis_repro_sums` `:814`; `:1129` — прежнее идемпотентное сличение).
- **идемпотентность `client_ref`:** в дифе — только НОВЫЙ сентинел чтения `client_ref=REPRO_CLIENT_REF` («basis-repro»), тестовые тела `_body(world, client_ref=…)` и текст docs. Логика не менялась.
- **гард роутеров:** `RequiredUser` — 2 совпадения в дифе, оба в тексте docs; `dependencies=[` — 0; `@router.` — 1 (docs). `planning_screen.py`: `RequiredUser` база/HEAD 2/2, декораторов 1/1, `_user: CurrentUser = RequiredUser` — `:753`.
- **модель «эталон—цепочка—факт»:** только новая `dict_scrap_rate` и синхронный литерал CHECK (`mass_g <> 0`, REQ-6 — предписано брифом). Секретов в дифе — 0 (regex по `+`-строкам).

## Ручные пересчёты (вход → ожидание → факт)

- REQ-4/REQ-3 «экран = запись» — три мира в таблице (2): 175 / 6.13 / 16.12 = сервер = фронт = запись; без ставки 185 / 6.15 / 16.35.
- REQ-1: фикстура 033 — ВЭД 28.00, Выставка 27.00, Розница 37.00 (не сдвинулись) + «ТестОкр1» 1.13 (= r2(1.249)=1.25 − 0.12), «ТестОкр2» 11.12 (= 12.35 − 1.23); `release_orders` новых 0.00 (строк заказов нет).
- REQ-2: `basis_repro` трёх миров = ручной расчёт от базиса без входов (250 / 81.13 / 91.12).

## Сверка чисел с заморозкой (`docs/handoff/033-freeze.md`, `cd0d11b`)

| Число | Заморозка (Linux, дерево 62932d0) | Гейт к.3 (2026-12-22, код 62932d0) | Итог |
|---|---|---|---|
| pytest | 1115 passed / 0 failed / 0 skipped / 11 deselected (1241.60s) | 1115 passed / 0 failed / 0 errors / 0 skipped / 11 deselected (1250.09s = 0:20:50) |
| ruff | All checks passed! | All checks passed! | сходится |
| npm test | 154 pass / 0 fail | tests 154 / pass 154 / fail 0 | сходится |
| npm run build | чист (20.78s) | чист (tsc + vite, 18.35s, rc=0) | сходится |
| smoke | 697 / 0 | ok: 697 / fail: 0 | сходится |
| ui-check | 63 / 0 | 63 steps / fails: 0, exit 0 | сходится |
| состав | 1115 = 1106 + 8 + 1; npm 154 = 151 + 2 + 1 | +32 item = 23 + 8 + 1 по файлам; npm +1 (`rollupParity33.test.ts:149`) | сходится |
| хуки | task-spec-complete rc=0, 0 байт; process-set-budget rc=0 | rc=0, 0 байт; rc=0, пусто; posttool-check по 48 файлам — чисто | сходится |

Заявки заморозки о адресах волны (`formulas.ts:311-314`, докстринг `:291-301`, `rollupParity33.test.ts:149`, `test_planning_formulas_033.py:161`, фикстура `:17-18/:116-133/:355-412/:427-434/:449-456`, `task-spec.md:170`, `docs/backlog.md:51`) — подтверждены на текущем дереве. Расхождений чисел и адресов нет; документ↔код в инкременте — расхождений не найдено.

## Дальше по канону

verify к.3 ****PASS**** → review круг 3 (последний по пределу трёх прогонов) на том же SHA `62932d0`. MR — только когда оба гейта дают `PASS` на одном SHA; открывает оператор.

## Архив

Круг 2 — PASS (`72e536d`, код `2511c60`): после волны review к.1; must_fix «scrapRates: {}» закрыт.
Круг 1 — PASS (`bafbebf`, код `ca8c056`).

### Круг 2 — PASS (`2511c60`)

verdict: **PASS**
commit: `2511c60` (последний код-коммит; прогон — на рабочем дереве `387891b` = `2511c60` + docs-only
заморозка; `git diff --stat 2511c60..HEAD -- src web tests migrations specs` — пусто)
base: `13fbb78`
предыдущий круг: verify к.1 **PASS** (`bafbebf`, код `ca8c056`); review к.1 **FAIL** (`5a81579`) → волна
правок `a3f95ff` (код+тесты, 12 файлов) + `2511c60` (тест-фикстуры web, 2 файла); с `ca8c056` по `2511c60`
изменились ровно эти 12 файлов — для остальных файлов инкремента адреса и выводы круга 1 остаются в силе
gate: `Hermes inline-делегат verifier · review (custom:aigw · glm-5.4@Finotdel2_GLM · reasoning high)` —
маршрут задан явно (`option: review`), объект результата `route.reasoning_effort = high`; в `config.yaml`
`agent.reasoning_effort` по-прежнему не задан. Роль — `.agents/agents/verifier.md` (тело после
фронтматтера — контракт). Один прогон, без перезапусков; делегат вернулся в ход (inline), 37 вызовов,
~26 мин (в т.ч. фоновый полный pytest).
ПРИМЕЧАНИЕ ОРКЕСТРАТОРА: в черновике делегата (`_scratch/gates/v2_verify-verdict.md`) строка `gate:` была
скопирована из круга 1 («default, эффорт не задан») и итерации («64 из 80») не совпали с трассой —
здесь исправлено по объекту результата. Отсутствие файла дифа — пропуск оркестратора (не успел
выгрузить до вызова): делегат сам сохранил `v2_fin-plan-033.diff`, область и base те же.
run: `2026-12-22`, область — инкремент `13fbb78..2511c60` (оба конца — SHA; 9 код/бриф-коммитов +
4 docs-only, 48 файлов). Файл дифа `fin-plan-033.diff` в `_scratch/gates` ОТСУТСТВОВАЛ — гейт сгенерировал
свою копию `v2_fin-plan-033.diff` (`git diff 13fbb78..387891b`, 6053 строк) и читал её диапазонами
вне предмета: посторонних коммитов в диапазоне нет
suite: `1114 passed / 0 failed / 0 errors / 0 skipped / 11 deselected` (1156 warnings, 1237.75s = 20:37) —
`env -u PYTHONPATH .venv/bin/python -m pytest -q -p no:cacheprovider` (полный прогон гейтом, фоном,
вывод в файл); `env -u PYTHONPATH .venv/bin/python -m ruff check --no-cache src tests` → All checks passed!;
`cd web; npm test` → tests 153 / pass 153 / fail 0 (3.57s); `cd web; npm run build` → tsc --noEmit чист,
vite built in 22.66s (rc=0); `node specs/023-e2-design/design/smoke.js` → `ok: 697  fail: 0` — PASS;
`node specs/023-e2-design/design/ui-check.js` → ui-runtime: 63 steps, fails: 0, exit 0

Наблюдательные хуки (`--gate`, CLI): `process-set-budget.mjs` — rc=0, пусто; `posttool-check.mjs` по всем
48 файлам инкремента — rc=0, вывод пуст на каждом; `task-spec-complete.mjs` (бриф 033) — **rc=0, но вывод
НЕ пуст**: «БРИФ НЕПОЛОН … Остатки несработавшей подстановки: `{}`». Причина — буквальный `{}` в тексте
дополнения брифа (`docs/task-specs/033-report-pack-ux-wave.task-spec.md:170`, «было жёстко `{}`»,
внесён в `a3f95ff`): детектор несработавших подстановок принимает его за плейсхолдер. В круге 1 вывод был
пуст (литерала в брифе не было). Ложное срабатывание, не дефект брифа — см. should_fix №1.

Контроль состояния репо после гейта: `git status --short` пуст, HEAD `387891b`, `git worktree list` — только
main, `git stash list` пуст, `.pytest_cache` не создан (`-p no:cacheprovider`), ruff — `--no-cache`.
Правок в репо нет.

### Ограничения утверждения

- **Среда:** Linux / Python 3.13.5 (`.venv/bin/python`) / Node v26.12.1. `greenlet 3.5.6` в `.venv`
  импортируется (`env -u PYTHONPATH`) — greenlet-ограничение круга 1 (deferred №3) в этом venv не
  воспроизводится. `web/dist/index.html` собран (`npm run build` гейта) — env-зависимый тест
  `test_deletion_by_filter_is_not_supported` (deferred №2 круга 1) прошёл в полном прогоне.
- **Хост под нагрузкой** (фоновый полный pytest шёл параллельно с npm/точечными прогонами гейта):
  20:37 против 21:15 в заморозке; число и состав те же.
- `deselect 11` — маркер `slow` (`addopts = -m 'not slow'`), `--collect-only`: `1114/1125 tests collected
  (11 deselected)`; `skip` — 0; строк `failed/ERROR/SKIPPED/XFAIL` в логе нет.
- SQLite ≠ MS SQL: миграционные тесты 0022/0023 компилировали DDL под mssql, не исполняли на MS SQL.
- CI-контур (job `build`/`check`, smoke против healthcheck, Docker) не гнался — Docker на хосте недоступен.
- REQ-7 [=] (визуальная часть) — сборка типов, юнит-тесты, чтение кода; живым взглядом не проверялся
  (код REQ-7 волной не тронут).
- «Экран == Excel» — юнит-тестом `exportExcel.test.ts` (значения ячеек), не живой выгрузкой.
- Замер «экран = запись» (ниже) сделан скриптами вне репо на in-memory SQLite мира
  `tests/test_plan_versions.py::world` — не на живом экране и не на MS SQL.
- `.specify/feature.json` не читался (устаревший указатель); `docs/calc-assumptions.md` в репозитории
  отсутствует — сверять нечего.
- Дисциплина чтения: файлы репо — только `read_file` (диапазонами) и `search_files`. Shell использовался
  для запуска проверок/скриптов и счётчиков: `grep -c` по `git show 13fbb78:<файл>` (базовые счётчики
  `def test_` — в контекст попадали только числа), контекст одной удалённой строки — по собственной копии
  дифа в `_scratch` (не по файлу репо).

## must_fix

пусто.

## should_fix

1. **Хук `task-spec-complete` — ложное срабатывание на брифе 033.** `task-spec.md:170` содержит
   буквальный `{}` («must_fix — было жёстко `{}`») → хук печатает «БРИФ НЕПОЛОН / Остатки
   несработавшей подстановки: {}» (rc=0, наблюдательный). Бриф полон; чтобы вывод хука снова был пуст —
   переформулировать строку без `{}` (например, «было пустым словарём»). Docs-only, поведения не меняет;
   по правилу «правка после PASS» — только с тем же числом зелёных и строкой в вердикте, либо в MR.
2. **nit review к.1 №2** (`pvChangeTotal` — дубль «Итого» «Изм ПВ» в `OutputTable.tsx`/`exportExcel.ts`)
   и **№3** (литерал CHECK в `specs/019` — исторический, упомянуть в MR) — вне мандата волны, не делались
   (заморозка: «НЕ СДЕЛАНО»). Остаются в backlog / описание MR.

## deferred

Неблокирующее; строки в [docs/backlog.md](../backlog.md) этим вердиктом НЕ вписываются.

1. **F21 (D1 заморозки, уже в backlog):** `basis_repro_sums` делает второй `load_operands` на каждый GET
   `release_plan` (`screen_version.py:814`). Замер latency — «С измеренным эффектом».
2. **Env-зависимости, pre-existing (база 13fbb78):** `requirements-dev.txt` без `greenlet` (в данном venv
   стоит 3.5.6); полный pytest требует собранного `web/dist` (`main.py` регистрирует SPA-catch-all только
   при `web/dist/index.html`). → «С измеренным эффектом» (как в круге 1).
3. **REQ-7, прототип:** шаги ui-check/smoke для новых колонок и UX не добавлялись — осознанное отступление
   №3 заморозки (закрыто юнит-тестами продукта; 697/63 без прироста). → «Косметика».
4. **Наблюдение (pre-existing, вне 033):** в режиме «— новая» (нет версий под базисом) `release_plan`
   отдаёт пустые `declared_current`/`transfers`, даже если для пары объявлены пачки через API —
   `formation_ids = ∅` → `_declared_current` → `[]` (`planning_screen.py:869-874`, design 035/П.2 «чистый
   старт»). На инкремент не влияет; учтено в постановке замера «экран = запись» (см. ниже).

Обязан перепроверить человек (human_recheck): (1) накат миграций 0022 (`dict_scrap_rate`, сид пуст) и 0023
(`CHECK → ck_declared_input_row_mass_signed`, `WITH CHECK ADD`) на копии `app_fin_plan_db` (MS SQL) +
откаты; (2) живой взгляд на экран: **тултип брака в месяце as_of со ставкой в справочнике** (must_fix
закрыт юнит- (front), серверным тестом поля на проводе и сквозным замером гейта — на живом экране не
смотрелся), ввод доли 0.05 на экране справочника (границы 0..1 → 422 на живой форме), Δвып/Δзак, «Изм ПВ»,
экспорт Excel, UX-правки REQ-7; (3) CI-контур — в пайплайне.

## Правки после `PASS`

пусто.

## Трасса REQ (бриф `docs/task-specs/033-report-pack-ux-wave.task-spec.md` + дополнение `:167-177`; ФД 023 §4, Р-5)

Адреса — рабочее дерево `387891b` (код = `2511c60`). «НОВ» — добавлено/изменено волной (`a3f95ff`/`2511c60`).

| REQ | Код (`путь:строка`) | Проверка (команда + результат) | Итог |
|---|---|---|---|
| REQ-1 [Δ] «Расчётный выпуск» по направлению | `src/app/planning/formulas.py:332` (`compute_rollup`, `dir_calc` с `:423`), `:515` (`release_output`); `screen_version.py` — не менялся волной (+148/−0 за инкремент, только добавления); фронт `web/src/plan/formulas.ts:545` (`releaseOutput`), `OrdersTable.tsx:208/:212` (колонки) | `tests/test_planning_formulas_033.py` (2, в 1114), `rollupParity33.test.ts:207/:221` (в npm 153/0); замер гейта: `basis_repro` живого снимка — ВЭД pv 250.00/pn 200.00, Розница 0.00/10.00 (ставка 0.15 в мире: 260 → 250 за счёт брака января 20 → 30 — согласовано с REQ-4) | PASS |
| REQ-2 [Δ] Δвыпуска через воспроизведение базиса | `src/app/planning/screen_version.py:737` (`REPRO_CLIENT_REF = "basis-repro"`), `:740` (`basis_repro_sums`), `:814` (`compute_rollup(load_operands(…, check_fresh=False))`); `src/app/routers/planning_screen.py:889-914` (блок, `except DeclaredRejectedError` → `log.warning` → None), `:1006` (ключ ответа); фронт `OrdersTable.tsx:124-128/:208/:212`, `formulas.ts:568` | **should_fix №2 закрыт:** `tests/test_plan_versions.py:538` (A — файловый базис → ВЭД 260/200, Розница 0/10), `:549` (B — согласованная версия с declared-входами → 245/185, до согласования — числа A), `:584` (C — операнды мертвы → `basis_repro: null`, снимок жив) — НОВ, все в 1114; `releaseOrders` — `rollupParity33.test.ts:221` | PASS |
| REQ-3 [Δ] справочник «% планового брака» | `src/db/models.py:300-320` (`ScrapRate`/`dict_scrap_rate`, FK, unique, `rate` Numeric(6,4) — доля); `migrations/versions/0022_dict_scrap_rate.py:42-43` (revision, follows 0021), `:99` (downgrade с guard до DDL); `src/app/dictionaries_meta.py:112` (справочник в `DICTIONARIES`), `:131` (`rate`, type `number`), `:34-35` (`DictField.min_value/max_value` — НОВ), `:135-136` (0..1 — НОВ); **провод:** `src/app/routers/dictionaries.py:38` (`_clean_number` — НОВ: `Decimal(str(value))`, не-число/NaN/∞ → 422, границы → 422), `:105-108` (ветка `number` в `_clean_payload`, создание и правка — НОВ); **чтение:** `screen_version.py:586-587` (в `load_operands`), **ответ:** `planning_screen.py:113` (импорт — НОВ), `:954-961` (`scrap_rates` — тот же `select(ScrapRate.analytic_group_code, ScrapRate.rate)` ЦЕЛИКОМ, что и `load_operands` — НОВ), `:996` (ключ — НОВ); фронт `web/src/api.ts:593` (`scrap_rates: Record<string, string>` — НОВ), `model.ts:331-333` (`scrapRates` из снимка, `Number(rate)` — НОВ), `mock.ts:401` (`{}` — НОВ) | `test_migration_0022_dict_scrap_rate.py` (9); `test_dictionaries.py:130` (CRUD), `:192` (422 без обязательного), `:205` ×4 (НОВ: «abc»/−0.1/1.5/5 → 422), `:218` (НОВ: границы 0/1 включительные, «0.05» с формы принято, неверный PUT → 422, строка цела); `test_plan_versions.py:466/:487/:506` (НОВ: на проводе `{}` без записи / `"0.15"` строкой = Decimal 0.15 с записью); поле `number` в справочниках одно (`rate`) — поверхность регрессии прочих справочников нулевая | PASS |
| REQ-4 [Δ] брак — рабочее значение | `src/app/planning/formulas.py:252` (`working_brak`: `:273` закрытый → факт, `:275` as_of → max), `:389/:449` (as_of_month в свёртке); `screen_version.py:710` (`as_of_month`), `:713` (`scrap_rates` в операндах); фронт `formulas.ts:291` (`workingBrak`), `:417/:478` (`input.scrapRates?.[group] ?? 0`); `model.ts:331` (ставка из снимка — **must_fix закрыт**, прежде жёстко `{}`); `model.test.ts:61` (фикстура `scrap_rates` — НОВ) | `test_planning_formulas_033.py:111` (7 случаев трёх веток), `rollupParity33.test.ts:132/:149`; `model.test.ts:265` (НОВ: `buildScreenModel` + `computeAll`: brak 30 = max(20; 200×0.15), brakForecast 30 ≠ 0, brakFact 20, zmb 170; без ставки 20/0/180); **сквозной замер «экран = запись» — см. ниже** | PASS |
| REQ-5 [Δ] «Изм ПВ» | `web/src/plan/formulas.ts:591` (`pvChange`), `OutputTable.tsx:164/:353/:397`; экспорт `exportExcel.ts:366/:421/:462`; волной не тронуты | `formulas.test.ts:543`, `exportExcel.test.ts:316/:334` — в npm 153/0 | PASS |
| REQ-6 [Δ] перенос со знаком | сервер `src/app/declared_inputs/models.py:222` (`parse_declared_body`), `:290` (`period != request_period and mass_g == 0` → отказ; минус допускается — за инкремент `<= 0` → `== 0`); СУБД `migrations/versions/0023_declared_transfer_sign.py:53-54`, `:66-67` (`(period = request_period) OR (mass_g <> 0)`, `ck_declared_input_row_mass_signed`), `:97` (`WITH CHECK ADD`), `:109` (downgrade с guard до DDL); литерал `src/db/models.py:1108-1109`; фронт `formulas.ts:626` (`buildTransferDraft`), `:631` (`mass === 0 → null`), `saveflow.ts:416`, `InputCells.tsx:236` (`signedG`); nit волны: `drafts.ts:23` (`U+2212/U+2013 → минус` — НОВ) | `test_declared_inputs_write.py:321` (`test_negative_transfer_accepted`), `:350` (`test_zero_transfer_rejected`), `test_migration_0023_*` (9), `test_migration_0018_*` (9, исторический); npm `formulas.test.ts:401`, `saveflow.test.ts:263` («-12000.000» в payload), `drafts.test.ts:52` (НОВ, +7 asserts) и `:39` (переписан: U+2212 → −12000.5) | PASS |
| REQ-7 [=] UX-косметика | (а) `Toolbar.tsx:182/:206/:260` (`width: "max-content"`); (б) `Toolbar.tsx:194/:218` (`.fp-dot-s` у поля), `:133` (в пункте); (в) `Toolbar.tsx:371` (`IconFileText`), `:415` (`IconDeviceFloppy`); (г) `PlanOutputPage.tsx:1523-1530` (модал «Согласовать черновик?» / «Статус → согласованный, версия станет эталоном.»); (д) тултипы — `SaveDialogs.tsx` (сокращён текст «Записать»), (е) `exportExcel.ts:199-203` («Расч. выпуск (за пересечение)»/«Δвып»/«Δзак»), `:394` («Изм ПВ»). Волной не тронуты (кроме `exportExcel.test.ts:78` — фикстура `scrap_rates: {}`) | `npm run build` → tsc чист, vite 22.66s; `npm test` 153/0 (`toolbarOptions.test.ts:125`, `exportExcel.test.ts:277/:302/:316/:334`). Визуальная часть — human_recheck | PASS |
| REQ-8 числа | `docs/handoff/033-freeze.md` | Шесть команд прогнаны гейтом, числа = заморозке (таблица ниже); deselect 11 назван; состав прироста доказан по файлам (ниже) | PASS |

**must_fix review к.1 — закрытие (подтверждено кодом и прогонами).** Каждый из пяти пунктов фикса
(`docs/gates/033-review.md`): (а) `planning_screen.py:954-961/:996` — `scrap_rates` в ответе, читается тем же
select'ом, что `load_operands` (`screen_version.py:586-587`), без фильтров → источник один; (б) `api.ts:593`
— обязательное (не опциональное) поле `ReleasePlanSnapshot`, tsc чист → все конструкторы снимка несут
поле (`mock.ts:401`, фикстуры `model.test.ts:61`, `exportExcel.test.ts:78`); (в) `model.ts:331-333` —
`scrapRates` из `snapshot.scrap_rates`, литерал `{}` удалён; (г) `mock.ts:401`; (д) `model.test.ts:265` —
тест со ставкой через `buildScreenModel` → `computeAll` (30/30/20/170; без ставки 20/0/180). Серверная
сверка поля на проводе — `test_plan_versions.py:487` (`{}`) и `:506` (`"0.15"` → `Decimal 0.15`, `isinstance str`).
Гард роутера не тронут (`dependencies` `planning_screen.py` волной не менялись — диф файла: +18/−0).

## Обязательные замеры

### (4) «Экран = запись» на живом снимке со ставкой (must_fix review к.1 — ставки фикстуры напрямую НЕ считается)

Скрипты вне репо (`/opt/data/workspace/_scratch/gates/`): `v2_screen_eq_write.py` (pytest,
`-c pyproject.toml --rootdir=.`, фикстуры `tests/conftest.py` + мир `tests/test_plan_versions.py::world`),
`v2_screen_eq_write.mts` (node, импорт `web/src/plan/model.ts` и `formulas.ts` продукта), `v2_compare.py`
(сравнение сторон), артефакты `v2_snapshot_with_rate.json` / `v2_server_side.json` / `v2_front_side.json` /
`v2_screen_eq_write.compare.json`. `1 passed in 3.83s`; node rc=0.

Постановка. В мире справочник получает запись `00001 = 0.15` (as_of слепка 2027-01-15 → месяц as_of 2027-01;
запуск ВЭД/00001 в январе 200, факт брака 20). Затем:
1. **ЗАПИСЬ (реальная):** POST версии с входами corr+trf (`_body(world)`, locks [F,T,T], ost_assign 2027-01-01)
   → из БД план «Итого»: `00001|2027-01-01 = 175.00`, `00001|2027-02-01 = 65.00`, `00002|2027-01-01 = −10.00`.
2. **ЭКРАН:** `GET /planning/release-plan?start=2026-12-01&horizon=3` → на проводе
   `scrap_rates = {"00001": "0.1500"}` (строка), `declared_current` 1 / `transfers` 1 (формирование = входы
   записанной версии), `basis_plan` 3 строки, `basis_repro` ВЭД 250.00/200.00. Фронт:
   `buildScreenModel(снимок).input.scrapRates = {"00001": 0.15}` — **из снимка, руками не подставлялась**;
   `asOfMonth = 2027-01-01`; `computeAll(input, model.savedManual, locks, ostAssign)`.
3. **ЗАПИСЬ (расчёт writer'а):** `load_operands(session, тело с теми же пачками)` →
   `operands.scrap_rates = {"00001": Decimal("0.1500")}` → `compute_rollup`.

Результат (строки «x.xx», сервер `Decimal.quantize(0.01)` ↔ фронт `r2().toFixed(2)`):

| Что | Сервер `compute_rollup` | Фронт `computeAll` (ставка с провода) | Запись (план «Итого» из БД) |
|---|---|---|---|
| ПВ 00001 дек / янв / фев | 0.00 / **175.00** / 65.00 | 0.00 / **175.00** / 65.00 | — / **175.00** / 65.00 |
| брак 00001 (рабочий; факт · прогноз) янв | **30.00** (20.00 · 30.00) | **30.00** (20.00 · 30.00) | — |
| zmb 00001 янв (фронт; сервер pv напрямую) | — | 170.00 (= 200 − 30) | — |
| ПВ 00002 янв | −10.00 | −10.00 | −10.00 |
| dir_calc ВЭД («Клиенты ВЭД») дек/янв/фев | zap None/200/None, brak 0/**30**/0, ost 30/None/None, ez 0/0/40 | то же | — |
| rows ВЭД\|00001 ez/pn | 0/100, 0/50, 40/40 | то же | — |
| балансы b1/b2/d1/d2 по трём месяцам | 110/0/—/—; 40/165/−70/165; 40/65/0/−100 | то же | recorded_balances: 01\|00001 (−50, 175, −225), 02\|00001 (−10, −110, 100) |

Поэлементное сравнение свёрток: **104 сравнения (группы/dir_calc/строки/балансы, поля pv, brak, brak_fact,
brak_forecast, ost_in, ost_total, tr, ez, pn, zap, ost, b1, b2, d1, d2) — 0 числовых расхождений**;
записанный план «Итого» = ПВ фронтовой свёртки по каждому (группа, месяц). Отличия только в составе ключей,
не в числах: сервер ключует направление кодом канала (`ВЭД`), фронт — именем витрины (`Клиенты ВЭД`,
`CODE_TO_VITRINE`; сверено через синонимию по `snapshot.directions`); фронт держит в `groups` все группы
справочника — у групп без данных (00003…00010) все поля `0.00`/`null`. Полей `zmb`/`zap` в серверном
`GroupMonthCalc` нет (pv считается напрямую) — не сравнивались.
**Негативный контроль:** та же свёртка с `scrap_rates = {}` на обеих сторонах → ПВ 00001 янв **185.00**
(брак 20 = факт), меняется только месяц as_of (индекс 1) на обеих сторонах → замер чувствителен к ставке.
Вывод: ставка справочника с провода доходит до расчёта экрана и даёт числа, равные серверной свёртке
и фактически записанному плану. Инвариант «экран = запись» при заданной ставке — держится.

### (5) Состав числа `1114 = 1106 + 8` по файлам

`pytest --collect-only -q` на HEAD: `1114/1125 tests collected (11 deselected)`, 62 файла. По дифу `tests/`:
инкремент `13fbb78..2511c60` — `+29 / −1 def test_` (−1 — переименование на месте в
`test_declared_inputs_write.py`) + 3 expands параметризации = **+31 item = 23 (круг 1: 1083 → 1106) + 8 (волна)**;
волна `a3f95ff..2511c60` — `+5 def`, `−0`, одна параметризация ×4.

| Файл | База 13fbb78 (def / собрано) | HEAD (def / собрано) | Δ собрано | Круг 1 / волна |
|---|---|---|---|---|
| `tests/test_dictionaries.py` | 11 / 11 | 15 / 18 (parametrize ×4 → +3) | **+7** | +2 / **+5** (`:205` ×4, `:218`) |
| `tests/test_plan_versions.py` | 31 / 31 | 35 / 35 | **+4** | +1 / **+3** (`:538/:549/:584`) |
| `tests/test_planning_formulas_033.py` (новый) | — | 2 / 2 | +2 | +2 / 0 |
| `tests/test_migration_0022_dict_scrap_rate.py` (новый) | — | 9 / 9 | +9 | +9 / 0 |
| `tests/test_migration_0023_declared_transfer_sign.py` (новый) | — | 9 / 9 | +9 | +9 / 0 |
| `tests/test_declared_inputs_write.py` | 42 / 42 | 42 / 42 | 0 | 0 / 0 (переименование) |
| `tests/test_migration_0018_declared_mass_sign.py` | 9 / 9 | 9 / 9 | 0 | 0 / 0 (переписан) |
| **Итого** | **1083** | **1114** | **+31** | 23 / **+8** |

Точечный прогон семи тестовых файлов инкремента: `124 passed` (18+35+2+9+9+42+9, 275.67s);
`-k scrap_rate` по двум файлам волны: `8 passed`. npm `153 = 151 + 2`: `model.test.ts` +1 (`:265`),
`drafts.test.ts` +1 (`:52`); переписаны на месте: `drafts.test.ts:39`, фикстура `exportExcel.test.ts:78`.

### (6) Запретные зоны инкрементом не тронуты

По `git diff --name-only 13fbb78..2511c60` (48 файлов) и grep по дифу `13fbb78..387891b`:
- **`src/app/declared_inputs/writer.py`** (fresh-семантика 036, write-путь) — в диффе НЕТ.
- **fresh-семантика:** `screen_version.py` за инкремент `+148 / −0` (удалённых строк 0) — блок
  `check_fresh` (`:597-607`) не тронут; единственное употребление — НОВЫЙ сентинел чтения
  `REPRO_CLIENT_REF = "basis-repro"` (`:737`) и `load_operands(…, check_fresh=False)` в `basis_repro_sums`
  (`:814`) — тело не пишется.
- **идемпотентность `client_ref`:** в диффе — только сентинел `basis-repro`, тестовые тела
  (`_body(world, client_ref=…)`, `_insert_batch` в миграционном тесте 0023) и сокращённый тултип
  `SaveDialogs.tsx` (удалена фраза про идемпотентность из текста модала — REQ-7д, не логика).
- **READ-scoped входов:** `_formation_batch_ids`/`_declared_current`/`_versions_under` не менялись
  (`planning_screen.py` за инкремент: волна +18/−0 — импорт, словарь `scrap_rates`, ключ ответа).
- **модель «эталон—цепочка—факт»:** только новая `dict_scrap_rate` и синхронный литерал CHECK
  (`models.py:1108-1109`). `declared_inputs/models.py` — единственная логическая правка: перенос
  `mass_g <= 0` → `mass_g == 0` (REQ-6, предписано брифом).

## Ручные пересчёты (вход → ожидание → факт)

- **REQ-3/REQ-4, «экран = запись»:** 200 × 0.15 = 30 > факт 20 → рабочий брак 30, zmb 170, ПВ янв =
  170 + 30 (ЕщеЗаяв) − 25 (перенос) = **175** — сервер, фронт и записанный план дают 175.00; без ставки
  185.00 (= 170 + 30 − 25 + 10 брака). Дек (закрытый, факта нет) — 0; фев (будущий) — 0.
- **REQ-2:** `basis_repro` ВЭД = pv 250.00 / pn 200.00 в мире со ставкой (тест A без ставки — 260/200:
  разница 10 = брак января 30 − 20); Розница 0.00/10.00 — как в A.
- **REQ-6:** парсер — перенос `0.000` и `-0.000` отвергнуты, корректировка 0 валидна (`models.py:290` —
  условие только для `period != request_period`); тесты `:321/:350` зелёные.
- **parseNum (nit):** `−40 000` → −40000, `–15,5` → −15.5, `1–2` → null (`drafts.test.ts:52`).

## Сверка чисел с заморозкой (`docs/handoff/033-freeze.md`)

| Число | Заморозка (Windows / Py3.12, дерево 2511c60) | Гейт к.2 (2026-12-22, код 2511c60, Linux / Py3.13.5) | Итог |
|---|---|---|---|
| pytest | 1114 passed / 0 failed / 0 skipped / 11 deselected (1275.19s) | 1114 passed / 0 failed / 0 errors / 0 skipped / 11 deselected (1237.75s) | сходится |
| ruff | All checks passed! | All checks passed! | сходится |
| npm test | 153 pass / 0 fail | 153 pass / 0 fail | сходится |
| npm run build | чист (tsc + vite, 21.95s) | чист (tsc + vite, 22.66s, rc=0) | сходится |
| smoke | ok: 697 / fail: 0 — PASS | ok: 697 / fail: 0 — PASS | сходится |
| ui-check | 63 steps / fails: 0 | 63 steps / fails: 0, exit 0 | сходится |
| состав | 1114 = 1106 + 8; npm 153 = 151 + 2 | +31 item по дифу = 23 + 8; по файлам — таблица выше; npm +2 | сходится |

Заявки заморозки о адресах волны (`planning_screen.py:113/:954/:996`, `api.ts:593`, `model.ts:331`,
`mock.ts:401`, `model.test.ts:265`, `test_plan_versions.py:487/:506/:538/:549/:584`,
`dictionaries.py:38/:108`, `dictionaries_meta.py:34/:135-136`, `test_dictionaries.py:205/:218`,
`drafts.ts:23`, `drafts.test.ts:52`) — все подтверждены на текущем дереве. Расхождений чисел и адресов нет.
В рамках инкремента (код + бриф + заморозка) документ↔код расхождений не найдено; `task-spec-complete` —
ложное срабатывание (should_fix №1), не неполнота брифа.

## Дальше по канону

verify к.2 **PASS** → review круг 2 (предел — три прогона, это второй). MR — только когда оба гейта
дают `PASS` на одном SHA (`2511c60`); открывает оператор.

Круг 1 — PASS (`bafbebf`, код `ca8c056`): 1106/0/0/11, ruff чист, npm 151/0, build чист, smoke 697/0,
ui-check 63/0; deferred №1 круга 1 (нет серверного теста `basis_repro` в ответе) — ЗАКРЫТ волной
(`test_plan_versions.py:538/:549/:584`).

### Круг 1 — PASS (`ca8c056`, до волны правок; действующие адреса — в круге 2)
verdict: **PASS**
commit: `ca8c056` (прогон — на рабочем дереве `1d78364` = `ca8c056` + заморозка-документ
`docs/handoff/033-freeze.md`, docs-only; код идентичен `ca8c056`)
base: `13fbb78`
предыдший круг: нет (круг 1)
gate: `Hermes inline-делегат verifier · default (custom:aigw · glm-5.4@Finotdel2_GLM · reasoning_effort
не задан: ключа `agent.reasoning_effort` в `config.yaml` нет, `model.reasoning_overrides` пуст →
уровень = умолчание модели, НЕ явный high; маршрут брифа — GLM-5.3 · high). Роль —
`.agents/agents/verifier.md` (тело после фронтматтера — контракт). Один прогон, без перезапусков;
делегат вернулся в ход (inline), 73 итерации из 80
run: `2026-12-21`, область — инкремент `13fbb78..ca8c056` (оба конца — SHA; 7 коммитов:
`0a42ae1` П.1+П.4, `38beee4` П.2-сервер, `e410f83` П.2+П.5-фронт, `dae1ec2` бриф docs-only,
`1024a26` П.3, `c4ab72f` П.6, `ca8c056` П.7; 42 файла, 3283+/193−)
вне предмета: посторонних коммитов в диапазоне нет
suite: `1106 passed / 0 failed / 0 errors / 0 skipped / 11 deselected` (1127 warnings, 1256.82s) —
команда `.venv/bin/python -m pytest -q` (полный прогон гейтом, RUN 2, вывод в файл);
линт и типы — `.venv/bin/python -m ruff check src tests` → All checks passed!;
`cd web; npm test` → tests 151 / pass 151 / fail 0; `cd web; npm run build` → tsc --noEmit чист,
vite built in 19.98s (rc=0); `node specs/023-e2-design/design/smoke.js` → ok: 697 / fail: 0 — PASS;
`node specs/023-e2-design/design/ui-check.js` → ui-runtime: 63 steps, fails: 0, exit 0

Наблюдательные скрипты плагина (`--gate`, CLI; прогнаны оркестратором и повторно верификатором):
`task-spec-complete.mjs` (бриф 033) — rc=0, **вывод пуст** (обязательные разделы «Номер окна»,
«Состав пачки», «Откуда читать», «База инкремента» на месте, маркеров и остатков подстановки нет);
`process-set-budget.mjs` — rc=0, пусто; `posttool-check.mjs` по всем 42 файлам инкремента — rc=0 на
каждом, пусто (конфига `.agents/posttool-check.json` нет, молчание — норма).

Вердикт делегата: `schema_valid`, `touched_repo: false`. Контроль оркестратора после возврата:
`git status --porcelain` пуст, `git diff --stat` пуст, `git worktree list` — только main (worktree базы
`13fbb78` для проверки env-зависимого теста создан и удалён), `git stash list` пуст — проверяющий код
не правил. Ключевые заявки делегата перепроверены оркестратором: числа полного pytest — по логам
обоих прогонов; ручные пересчёты — повторным запуском `recount_033.py` (сервер) — те же числа;
сквозной тест `basis_repro` вне репо — повторный запуск `1 passed`; адреса `путь:строка` — grep.

### Ограничения утверждения

- **Два прогона pytest.** RUN 1 (первым, до `npm run build`): `1 failed, 1105 passed, 11 deselected
  in 1273.45s` — упал `tests/test_capture_purge_delete.py::test_deletion_by_filter_is_not_supported`
  (`DELETE …/capture/batches/` → 307 вместо 404/405). Причина — окружение, не инкремент:
  `src/app/main.py:128-136` регистрирует SPA-catch-all только при собранном `web/dist/index.html`;
  без него Starlette делает `redirect_slashes` 307. Доказано делегатом: на базе `13fbb78` (worktree)
  тест падает без `web/dist` и проходит с ним; ни `main.py`, ни тест инкремент не трогал. RUN 2
  (после `npm run build` по мандату): `1106 passed` — число и состав = заморозке (1106 / 0 / 0 / 11).
  `web/dist` — gitignored, на дерево не влияет. См. deferred №2.
- `deselect 11` — маркер `slow` (`addopts = -m 'not slow'`, `pyproject.toml:36`; нагрузочные
  `tests/test_capture_load_volume.py` ×7, `tests/test_capture_purge_volume.py` ×4, живая БД не
  поднимается), состав неизменен с 029; не запускались. `skip` — 0.
- **Среда отличалась от заморозки:** Linux / Python 3.13.5 (`.venv/bin/python`) / Node v26.12.1 против
  Windows / Py3.12 (`.venv/Scripts/python`). Числа сошлись по всем шести командам.
- **greenlet:** venv из `requirements-dev.txt` на Linux не содержит `greenlet` — без него все DB-тесты
  ERROR в setup (`ValueError: the greenlet library is required`). Полный pytest шёл с `greenlet 3.5.6`
  в `/opt/data/workspace/_scratch/gates/pylibs` (`pip --target`, вне venv и репо) через `PYTHONPATH`.
  Pre-existing, к 033 не относится. См. deferred №3.
- SQLite ≠ MS SQL: тесты шли на aiosqlite; миграционные тесты 0022/0023 компилировали DDL под
  диалект mssql, но не исполняли его на MS SQL. Накат на копии `app_fin_plan_db` — человек.
- CI-контур не гнался: job `build`/`check` `.gitlab-ci.yml` (ruff + pytest внутри test-образа), smoke
  против healthcheck, Docker — на хосте недоступны (docker daemon нет).
- REQ-7 [=] (визуальная часть: ширина списков, цвет точки, значки, модалы, тултипы) подтверждён
  сборкой типов, юнит-тестами (`toolbarOptions`, `exportExcel`) и чтением кода — не живым взглядом.
- «Экран == Excel» сверен только юнит-тестом `exportExcel.test.ts` (значения ячеек), не живой
  выгрузкой.
- Сквозной замер блока `basis_repro` в ответе `release_plan` сделан тестом ВНЕ репо
  (`/opt/data/workspace/_scratch/gates/test_verify_033_basis_repro.py`, фикстуры
  `tests/test_plan_versions.py`, сценарии A/B/C, `1 passed`) — в репо такого теста нет (deferred №1).
- `.specify/feature.json` → `specs/019-declared-inputs` — устаревший указатель, не источник
  требований 033 (источник — бриф + ФД 023). `docs/calc-assumptions.md` в репозитории отсутствует —
  сверять нечего.

## must_fix

пусто.

## should_fix

пусто.

## deferred

Нест блокирующее; целевой раздел [docs/backlog.md](../backlog.md) указан, строки в бэклог этим
вердиктом НЕ вписаны (вне мандата гейта — волнa правок review / следующее плановое окно).

1. **REQ-2, покрытие.** Серверного теста блока `basis_repro` в ответе `release_plan` нет (бриф,
   «Проверка»: «серверный тест воспроизведения (фикстура: базис с входами, текущий с черновиками)»);
   в `tests/` нет ни одной ссылки на `basis_repro` (только комментарий
   `tests/test_planning_formulas_033.py:228`) — формулировка заморозки «проводка роутера покрыта
   degradation-веткой» неточна: проводка не покрыта вовсе. Поведение подтверждено замером гейта
   (A файловый базис → ВЭД pv 260/pn 200; B версия с declared-входами → 245/185; C операнды мертвы →
   200, `basis_repro: null`, снимок жив). Кандидат в тест — файл замера. → «С измеренным эффектом».
2. **Env-зависимый тест (pre-existing, база 13fbb78).**
   `tests/test_capture_purge_delete.py:435` `test_deletion_by_filter_is_not_supported` зависит от
   наличия собранного `web/dist` (без сборки SPA → 307 → FAIL). Варианты: сделать тест независимым
   (явный маршрут/`redirect_slashes`) или задокументировать `npm run build` как предусловие полного
   pytest. → «С измеренным эффектом».
3. **greenlet (pre-existing).** `requirements-dev.txt` без `greenlet`: на Linux venv асинхронный
   SQLAlchemy не поднимается, все DB-тесты ERROR в setup. В CI-образе могло собираться иначе — не
   проверялось. → «С измеренным эффектом».
4. **REQ-7, прототип.** Шаги ui-check/smoke для новых колонок и UX не добавлялись — осознанное
   отступление №3 заморозки (закрыто юнит-тестами продукта). → «Косметика».

Обязан перепроверить человек (human_recheck): (1) накат миграций 0022 (`dict_scrap_rate`, сид пуст)
и 0023 (CHECK → `ck_declared_input_row_mass_signed`, `WITH CHECK ADD`) на копии `app_fin_plan_db`
(MS SQL) + откаты на пустой таблице / без живых минус-переносов; (2) живой взгляд на экран:
дропдауны шире поля без скроллера, зелёная точка у поля, значки «Шаблон»/«Сохранить», confirm
«Согласовать» и reset-модал «Отменить», тултипы, справочник «% планового брака» (ввод ДОЛИ 0.05 = 5%),
клетка брака с тултипом «факт X · прогноз Y», экспорт Excel с «Расч. выпуск»/«Δвып»/«Δзак»/«Изм ПВ»;
(3) CI-контур (job `build`/`check`, smoke против healthcheck) — в пайплайне.

## Правки после `PASS`

пусто.

## Трасса REQ (бриф `docs/task-specs/033-report-pack-ux-wave.task-spec.md`; ФД `specs/023-e2-design/functional-design.md` §4, Р-5)

| REQ | Код (`путь:строка`, рабочее дерево = `ca8c056`) | Проверка (команда + результат) | Итог |
|---|---|---|---|
| REQ-1 [Δ] «Расчётный выпуск» по направлению | `src/app/planning/formulas.py:146` (dir_groups), `:421-476` (dir_calc в `compute_rollup`), `:515` (`release_output`); `src/app/planning/screen_version.py:667-683` (dir_pair_months из фактов); фронт `web/src/plan/formulas.ts:545` (`releaseOutput`), `OrdersTable.tsx:204` (колонка) | Ручной пересчёт из входов фикстуры 033 (пересечение дек+янв): ВЭД 28.00 / Выставка 27.00 / Розница 37.00 — сервер `release_output` = фронт `releaseOutput` = ручная сумма; без переносов то же число; без базиса → None/null; ΣПН `release_orders` 20/0/12. `test_planning_formulas_033.py` (в 1106), `rollupParity33.test.ts` (в npm 151/0) | PASS |
| REQ-2 [Δ] Δвыпуска через воспроизведение базиса | `src/app/planning/screen_version.py:737` (`REPRO_CLIENT_REF = "basis-repro"`), `:740-823` (`basis_repro_sums`: `PlanVersion.capture_id` + `PlanVersionInput` базисной версии, файловый базис — слепок батча, `check_fresh=False`); `src/app/routers/planning_screen.py:888-914` (блок, try/except → лог, None), `:988` (ключ ответа); фронт `OrdersTable.tsx:208/:212` (Δвып/Δзак), `formulas.ts:568` (`releaseOrders`) | Сквозной замер вне репо (A/B/C): A файловый базис → ВЭД pv 260.00/pn 200.00, Розница 0.00/10.00 = ручной расчёт; B согласованная версия с declared-входами (корректировка −15 фев) → 245.00/185.00 — входы базисной версии входят в воспроизведение; C операнды мертвы → HTTP 200, `basis_repro: null`, `basis_plan` жив. Повторный запуск оркестратором — `1 passed`. Теста в репо нет → deferred №1 | PASS |
| REQ-3 [Δ] справочник «% планового брака» | `src/db/models.py:300-320` (`dict_scrap_rate`: `analytic_group_code` Unicode(5) FK, unique, `rate` Numeric(6,4) — ДОЛЯ); `migrations/versions/0022_dict_scrap_rate.py:42` (revision ≤ 32), `:70-96` (сид пуст), `:54-67`/`:99-101` (guard отката ДО DDL); `src/app/dictionaries_meta.py:106-132` (DICTIONARIES, экран по /meta); `screen_version.py:583-588` (чтение в `load_operands`), `:713` (scrap_rates в операндах); `formulas.py:154/:388/:448` (`.get(group, 0)` — отсутствие = 0%) | Полный pytest: `test_migration_0022_dict_scrap_rate.py` (9), `test_dictionaries.py` CRUD-roundtrip + 422, `test_plan_versions.py::test_scrap_rate_feeds_working_brak_and_absence_is_zero` (без записи = факт; 0.15 → ПВ 175) — все в 1106; литерал CHECK `models.py:1107-1110` синхронен 0023 | PASS |
| REQ-4 [Δ] брак — рабочее значение | `src/app/planning/formulas.py:252-278` (`working_brak`), `:387-394` (zmb = zap − brak_work, pv по рабочему), `:446-451`; `screen_version.py:710` (`as_of_month`); фронт `formulas.ts:291-304` (`workingBrak`); `tests/golden/screen_rollup_033_fixture.json` | Ручной пересчёт 7 случаев (закрытый 4.00/None; as_of прогноз>факта 5.00/5.00; as_of факт>прогноза 6.00/1.00; без ставки 1.00/0.00; факта нет 3.00/3.00; будущий 0.00/None; слепки нет 9.00/None) — сервер = фронт; ПВ 00001 дек = 40.00 (с фактом было бы 43); балансы (30,96)→(23,82)→(9,10) = `expected` фикстуры; `test_working_brak_three_branches` + паритет | PASS |
| REQ-5 [Δ] «Изм ПВ» | `web/src/plan/formulas.ts:591-606` (`pvChange`), `OutputTable.tsx:173` (колонка), `:353`, `:397`; экспорт `exportExcel.ts:394/:421/:462`; базисные «Итого» — `model.ts` (bp) | Ручной запуск `pvChange`: pv [96,40,15], bp Dec 100/Jan 10 → −55; bp только Dec → −45; без базиса → null; per undefined → −110; положительная дельта → 40. `formulas.test.ts` (4 случая) в npm 151/0 | PASS |
| REQ-6 [Δ] перенос со знаком | сервер `src/app/declared_inputs/models.py:286-294` (минус допускается, ровно 0 запрещён), `:161-168` (`_parse_mass` без проверки знака); `src/app/routers/declared_inputs.py:67-72`; СУБД `migrations/versions/0023_declared_transfer_sign.py:66-67` (`(period = request_period) OR (mass_g <> 0)`, `ck_declared_input_row_mass_signed`), `:61-62` (литерал 0018), `:91-106` (WITH CHECK ADD), `:109-130` (guard отката ДО DDL, возврат литерала 0018); литерал `src/db/models.py:1107-1110`; `formulas.py:292-304` (`transfer_cell`); фронт `formulas.ts:626-634` (`buildTransferDraft`, 0 → null), `saveflow.ts:416`, `InputCells.tsx:236/:281`; ФД Р-5 поправлен (c4ab72f) | Ручной пересчёт: `parse_declared_body` −100 ПРИНЯТ, +100 ПРИНЯТ, `0.000` ОТВЕРГНУТ, `-0.000` ОТВЕРГНУТ, корректировка 0 ПРИНЯТ; тождество `transfer_cell`/`transferCell`: −100 jan→feb ≡ +100 feb→jan (jan +100, feb −100) — True; `buildTransferDraft(0,−100)` → `{mass:-100}`, `(100,−100)` → null. Тесты: `test_negative_transfer_accepted`, `test_zero_transfer_rejected`, `test_migration_0023_*` (9), `test_migration_0018_*` (исторический, голова = 0023); npm `formulas.test.ts`, `saveflow.test.ts` («-12000.000» в payload) | PASS |
| REQ-7 [=] UX-косметика | (а) `Toolbar.tsx:182/:206/:260` (`width max-content`); (б) `Toolbar.tsx:194/:218` (`.fp-dot-s` у поля), `screen.css:147-149`, `toolbarOptions.ts:167-170` («vNN» без ⬤); (в) `Toolbar.tsx:371` IconFileText, `:415` IconDeviceFloppy; (г) `PlanOutputPage.tsx:1323` (`onApprove → setApproveOpen`), `:1520-1545` (модал «Согласовать черновик?» / «Статус → согласованный, версия станет эталоном.»), `:1330` («Отменить» → `setResetOpen`), `:1492-1515` (reset-модал); (д) тултипы сокращены (диф c4ab72f..ca8c056); (е) `exportExcel.ts:199-203` («Расч. выпуск (за пересечение)»/«Δвып»/«Δзак»), `:394` («Изм ПВ») | `npm run build` → tsc чист, vite built; `npm test` 151/0 (`toolbarOptions.test.ts` — точка у поля, метки «vNN»; `exportExcel.test.ts` — колонки «Заказы»/«Выпуск»). Визуальная часть — human_recheck №2 | PASS |
| REQ-8 числа | `docs/handoff/033-freeze.md` | Шесть команд прогнаны гейтом, числа совпали с заморозкой (таблица ниже); deselect 11 назван | PASS |

Запретные зоны (по `git diff --name-only 13fbb78..ca8c056` и точечным дифам): `src/app/declared_inputs/writer.py`
(fresh-семантика 036, write-путь) в диффе НЕТ; `screen_version.py` — только добавления, блок `check_fresh`
не тронут, `basis_repro_sums` зовёт `load_operands(..., check_fresh=False)` только на чтение; идемпотентность
`client_ref` не тронута — `client_ref` в диффе лишь как НОВЫЙ сентинел чтения «basis-repro» (тело не пишется)
и в тестовых телах; READ-scoped входов — в `planning_screen.py` удалены только импорт-алиас и фрагмент
докстринга, `_formation_batch_ids`/`_declared_current`/`_versions_under` не менялись; модель «эталон—цепочка—
факт» — только новая `dict_scrap_rate` и синхронный литерал CHECK.

## Ручные пересчёты (вход → ожидание по спеке → факт из кода)

Скрипты гейта (вне репо, `/opt/data/workspace/_scratch/gates/`): `recount_033.py` (сервер),
`recount_033_web.mts` (фронт). Фикстура 033: месяцы 11.2026/12.2026/01.2027, locks [F,F,T],
ost_assign 01.2027, as_of 12.2026, scrap_rates {00001: 0.10}, basis_months {12.2026, 01.2027}.

- **REQ-1.** ВЭД: дек (20−2+5+0)=23, янв (0−0+0+5)=5 → 28.00; Выставка: дек (30−3)=27 → 27.00 (прогноз
  брака 30×0.1=3 при отсутствии факта); Розница: дек (40−1)=39, янв −2 (ez = 0+12−8−6) → 37.00. Сервер =
  фронт = вручную.
- **REQ-4.** ПВ группы 00001 = [96, 40, 15] (дек: 50 − 5 рабочий, не 2 факт − 5 перенос = 40), brak [4,5,0],
  tr [0,−5,5]; 00002 pv [0,42,−5], tr [0,+3,−3] (минус-перенос); балансы b1/b2 (30,96)→(23,82)→(9,10).
- **REQ-5.** pv [96,40,15] − bp {дек 100, янв 10} = −55; положительная дельта +40; без базиса null.
- **REQ-6.** Парсер: −100 принят, 0 и −0 отвергнуты у переноса, 0 корректировки принят (отмена).
  Тождество переноса со знаком — сервер и фронт.
- **REQ-2.** Мир: слепок as_of 2027-01-15, базис 100 (ПП 80/60/40), окно дек–фев. A: pv 30+180+50=260,
  pn 200. B: корректировка −15 фев → ez 35 → pv 245, pn 185. C: `rows_purged_at` → 200, `basis_repro:
  null`, `basis_plan` жив (8 строк).

## Критерии приёмки из брифа («Как понять, что задача готова»)

| Критерий | Итог | Чем подтверждён |
|---|---|---|
| Колонка «Расчётный выпуск» = (ΣЗапуск − ΣБрак) + Остатки + ΣЕщеЗаяв за пересечение, без переносов, одной суммой | PASS | Пересчёт REQ-1 (28/27/37, сервер = фронт = вручную); без переносов — то же число |
| Δвыпуска вторым расчётом от базисных операндов, сопоставима с Δзаказов | PASS | Сквозной замер A/B/C; Δзаказов `release_orders` (pn 200 → 185 при входах базисной версии); паритет `releaseOrders`; теста в репо нет — deferred №1 |
| Справочник % брака: модель, миграция 0022, экран (DICTIONARIES), чтение | PASS | 9 миграционных тестов + CRUD-roundtrip + 422 + чтение с/без записи (1106); `dictionaries_meta.py:106-132` |
| Брак — рабочее значение (3 ветви), тултип, ПВ/балансы/снимок по рабочему, golden | PASS | Пересчёт REQ-4 (7 случаев), ПВ дек 40 (не 43), балансы = golden; `brak_fact`/`brak_forecast` — сырьё тултипа |
| «Изм ПВ» = ПВ_тек − «Итого» базиса за пересечение; без базиса пусто | PASS | Пересчёт REQ-5 (−55/−45/null/−110/+40); `formulas.test.ts`; `OutputTable.tsx:173`, `exportExcel.ts:394` |
| Перенос −100 на январе = +100 январю из февраля (ввод, редактор, сервер, формула) | PASS | Пересчёт REQ-6 (парсер, тождество transfer_cell, `buildTransferDraft`, `saveflow === 0`); тесты сервера/миграции/npm |
| UX: 6 правок владельца | PASS | tsc + юнит-тесты (метки без точки, экспорт колонок) + чтение структуры; живой взгляд — human_recheck |
| Числа прогонов в заморозке, состав прироста, skip названы | PASS | Шесть чисел сошлись (таблица ниже); прирост pytest +23 (2+9+9+2+1), npm +12 (5+2+4+1) сходится; skip 0, deselect 11 назван. Неточность заморозки про «degradation-ветку» — deferred №1 |

## Сверка чисел с заморозкой (`docs/handoff/033-freeze.md`)

| Число | Заморозка (Windows / Py3.12) | Гейт (2026-12-21, код `ca8c056`, Linux / Py3.13.5) | Итог |
|---|---|---|---|
| pytest | 1106 passed / 0 failed / 0 skipped / 11 deselected (379.90s) | 1106 passed / 0 failed / 0 skipped / 11 deselected (1256.82s, RUN 2; RUN 1 — 1 env-зависимый failed, см. ограничения) | сходится |
| ruff | All checks passed! | All checks passed! | сходится |
| npm test | 151 pass / 0 fail | 151 pass / 0 fail (3.42s) | сходится |
| npm run build | чист (tsc + vite, 23.99s) | чист (tsc + vite, 19.98s, exit 0) | сходится |
| smoke | ok: 697 / fail: 0 — PASS | ok: 697 / fail: 0 — PASS | сходится |
| ui-check | 63 steps / fails: 0 | 63 steps / fails: 0, exit 0 | сходится |

`skip` — 0; `deselect 11` — маркер slow (живая БД), назван. Расхождений чисел нет.


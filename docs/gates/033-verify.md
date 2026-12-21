# Вердикт гейта — фича `033` «отчётная пачка Э2-3 + UX-хвост приёмки 035/036»

> Канон — `standarts/templates/gate-verdict-template.md`; при расхождении главнее канон.

## Круг 1 — АКТУАЛЬНЫЙ ВЕРДИКТ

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

## Архив

пусто (круг 1).

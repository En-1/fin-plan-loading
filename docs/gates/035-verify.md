# Вердикт гейта — фича `035` «волна приёмки 034: модель „эталон — цепочка — факт“, флоу сохранения, шапка»

> Канон — `standarts/templates/gate-verdict-template.md`; при расхождении главнее канон.

## Круг 1 — АКТУАЛЬНЫЙ ВЕРДИКТ

verdict: **PASS**
commit: `d62799f` (прогон — на рабочем дереве `082e39b` = `d62799f` + заморозка-документ; код идентичен `d62799f`)
base: `5314867`
предыдущий круг: нет (круг 1)
gate: `/speckit-verify` → субагент `verify` (GLM-5.3 · medium), **один** прогон, без перезапусков
run: `2026-12-16`, область — инкремент `5314867..d62799f` (оба конца — SHA)
вне предмета: посторонних коммитов в диапазоне нет — ровно три: `f29fe1d` (сервер П.1/П.4/П.5) +
`0eb8f02` (фронт П.2/П.3/П.5/П.6) + `d62799f` (П.7: прототип-демо, смоук/ui-check, golden-семантика);
коммит заморозки `082e39b` — документ, идёт после `d62799f` и в диапазон не входит
suite: `1084 passed / 0 failed / 0 skipped / 11 deselected` — команда
`.venv/Scripts/python -m pytest -q` (341.92s, вывод в файл по грабле заморозки);
`.venv/Scripts/python -m ruff check src tests` → All checks passed!; `cd web; npm test` →
136 pass / 0 fail; `cd web; npm run build` → чист (tsc --noEmit + vite build, 23.30s);
`node specs/023-e2-design/design/smoke.js` → ok: 697 / fail: 0 + 8 строк
(scopeInputs ×2 — 032; versionsUnderBasis, applyFreshVersion — 034; basisOptions, modeOf,
versionScope, parentForNew — 035) — PASS; `node specs/023-e2-design/design/ui-check.js` →
60 steps / fails: 0

Наблюдательные скрипты плагина (`--gate`, CLI): `task-spec-complete.mjs` (бриф 035) — пусто;
`process-set-budget.mjs` — пусто; `posttool-check.mjs` по всем 18 файлам инкремента — пусто
(конфига `.agents/posttool-check.json` нет, молчание — норма). Замечаний скриптов нет.

### Ограничения утверждения

- `deselect 11` — маркер `slow` (живая БД не поднимается), состав неизменен с 029; `skip` — 0.
- МИГРАЦИЙ НЕТ (бриф, «Что точно не входит»): наката/деплой-шага 035 не существует — миграционные
  тесты в прогоне — база 034.
- Смоук/ui-check гоняются на чистых функциях прототипа (DOM-модель), не на web-сборке: стыковку
  `api.ts` ↔ снимок/payload ловит только `npm run build` — прогнан, чист. Прототип-функции —
  аналоги web-правил (basisOptions↔versionSelectOptions, modeOf↔modeOfVersion,
  versionScope↔versionScopeParams, parentForNew↔parentForNewVersion) — сверено по коду.
- Поведение самой страницы (`handleBasisChange`/`handleVersionChange`/`handleStaleConfirm` в
  `PlanOutputPage.tsx`) покрывается НЕ компонентным тестом (компонентных тестов страницы в базе нет
  и не было), а чистыми функциями `saveflow.ts`/`toolbarOptions.ts` + прототип-сценариями
  ui-check/smoke; живой e2e на контуре остаётся проверке владельца.
- Числа из сообщений промежуточных коммитов (`f29fe1d`: 96→100; `0eb8f02`: npm 131→136) гейтом
  отдельно не перепроверялись — по заморозке все шесть чисел сняты одной пачкой на `d62799f`; гейт
  снял их там же и сверил с заморозкой.
- Контрасты: стрелки — `--fp-ink` на `#fff` (16,4:1, CSS-комментарий), точка «есть свежее» —
  `--fp-warn` `#bf4a08` на `#fff` (5,0:1 ≥ 3:1); текст ≥4,5:1 — токены 034 не менялись. Значения
  заявлены в CSS-комментариях, визуальная проверка на собранном экране — за человеком.

## must_fix

пусто.

## should_fix

пусто.

## nit

1. `web/src/pages/PlanOutputPage.tsx:499` — комментарий «034/П.1: опции „Базиса“ — версии планов
   оси (вкл. черновики)» устарел после 035/П.1: ось фильтруется сервером (`_basis_versions`),
   черновиков в списке нет. Только текст, поведение не затрагивает.
2. `docs/handoff/035-freeze.md` (раздел П.6, «`.fp-fdot`») — фактический CSS-класс
   `.fp-fresh-dot` (`web/src/plan/screen.css:208`): расхождение имени класса только в документе.

## deferred

пусто (новых отложенных нет; известные known-edge `client_ref` (months/ost_assign) и мёртвые сиды
миграционного теста 0021 — уже в `docs/backlog.md`, по брифу в волну не входят).

## Правки после `PASS`

пусто.

## Трасса REQ (бриф `docs/task-specs/035-basis-chain-fact-wave.task-spec.md`)

| REQ | Код (путь:строка) | Проверка (команда + результат) | Итог |
|---|---|---|---|
| REQ-1 = П.1 список «Базис» (состав/дефолт/свежесть после approve) | сервер `src/app/routers/planning_screen.py:598` `_basis_versions` — фильтр `or_(PlanVersion.id IS NULL, status == agreed)` `:622-629` (файловые + согласованные ⬤; черновики скрыты — дефект 7), `:668` `_default_basis` (поиск по ВСЕЙ оси: последний согласованный → последний файловый), `:816` (дефолт при `basis_batch_id=null`), `:836-843` (дефолт дописывается в выдачу вне топ-5 — дефект 8); фронт `web/src/plan/toolbarOptions.ts:144-150` (метки «vNN ⬤/⬡/файл»), `web/src/pages/PlanOutputPage.tsx:335-346` (догон автодефолта до последнего согласованного), `:501-503` (опции — отфильтрованная ось) | `pytest` → `test_planning_screen.py:640` `test_default_basis_agreed_outside_top5` (дефолт 120 при топ-5 из файловых 135-131; выдача `[135,134,133,132,131,120]`), `:691` `test_approve_makes_version_basis_and_default` (до: 110 нет, дефолт 101; после approve: `[110,101,100]`, дефолт 110) — оба зелёные (точечный прогон 7 passed + полный 1084/0); смоук-блок «basisOptions (035/П.1)» ok; ui-check «список базисов — только эталоны» ok | PASS |
| REQ-2 = П.2 дефолты и чистый старт | `web/src/pages/PlanOutputPage.tsx:249-262` `handleBasisChange` (смена базиса — ЧИСТЫЙ СТАРТ: versionId/captureId → null-дефолты сервера, `setDrafts(EMPTY_DRAFTS)`), `:269-276` `handleVersionChange` («— новая» (`id == null`) гасит черновики — дефект 3c; выбор версии — не гасит), `:284-298` `handleJumpToFormation` (пара кликом, «Версия» — по дефолт-правилу); сервер `src/app/routers/planning_screen.py:719` `_latest_version_under` (дефолт «Версии» = последняя сохранённая под базисом), `:852-856` (нет версий → «— новая»); `web/src/plan/saveflow.ts:117-130` `versionScopeParams` | `pytest` → `test_planning_screen.py:820` `test_scoped_inputs_follow_version_not_pair` (дефолт: базис 101 → «Версия» 110, входы 34.000/40.000 на месте; `version_is_new` → пусто; файловый 100 без версий → пусто); `npm test` → `saveflow.test.ts:837` (versionScopeParams: выбранная → `version_batch_id`, «— новая» → `version_is_new`, дефолт → `{}`); смоук «versionScope (035/П.2/П.4)» ok; ui-check «чистый старт» ok | PASS |
| REQ-3 = П.3 слепок-факт (не гасит, не меняет режим) | `web/src/plan/saveflow.ts:97-114` `modeOfVersion` (режим = (базис, версия), СЛЕПОК не участвует — строгость v8 снята решением 16.12); `web/src/pages/PlanOutputPage.tsx:483` (`modeInfo = modeOfVersion(selVersion)` — не зависит от слепка), `:1274` (`onCaptureChange={setCaptureId}` — смена слепка не трогает черновики/режим); список слепка — `toolbarOptions.ts:34-56` (как в 034: последний + из версии + ≤5 позже базиса, дата+время, точка «есть план») | `npm test` → `saveflow.test.ts:821` («режим = (базис, версия) — слепок НЕ участвует; identity → „Корректировка №X“»); `pytest` → `test_scoped_inputs_follow_version_not_pair` (смена слепка: входы версии 110 на месте на другом слепке — 34.000/40.000); смоук «modeOf (035/П.3)» ok | PASS |
| REQ-4 = П.4 накопление по цепочке (scoped от версии; состав записи) | сервер `src/app/routers/planning_screen.py:426-472` `_formation_batch_ids` (набор входов `PlanVersionInput` ВЫБРАННОЙ версии по `version_batch_id`, условие «слепок = основе версии» СНЯТО; запрос пачек ПАРЫ `:447-455` не тронут — метка/аудит 032 живы), `:755-770` (параметры `version_batch_id`/`version_is_new`), `:852-861` (дефолт/«— новая» → пусто); фронт `web/src/plan/saveflow.ts:132-142` `parentForNewVersion`, `:596-655` `buildPlanVersionPayload` (batchIds = действующие строки scoped-снимка + новая пачка — накопление; client_ref от набора входов НЕ зависит — идемпотентность 027 жива), `web/src/api.ts:601-614` | `pytest` → `test_plan_versions.py:1245` `test_correction_accumulates_chain_inputs` (v2 несёт пачки v1 (corr/trf) + новую пачку; витрина от v2: 20.000 + перенос v1 жив — дефект 6 снят), `test_planning_screen.py:917` `test_foreign_fresh_row_does_not_quash_scoped_key` (032-регресс в новой постановке — зелёный), `test_plan_versions.py:414` `test_idempotent_repeat_returns_same_version` (повтор = 200 существующей); golden: `test_plan_versions_golden.py:166/:171` (JSON `[9, 12]` структурно прежний — отступление 1 заморозки; семантика-докстринг обновлён); смоук versionScope/parentForNew ok | PASS |
| REQ-5 = П.5 флоу 2 клика + stale доводит запись (один цикл) | сервер `src/app/declared_inputs/writer.py:265-338` `check_fresh_operands` (ВСЕ поиски до отказа — один 409 с `fresh_operands` ОБЕИХ осей), `:488` (`publish_declared`); `src/app/planning/screen_version.py:599-603` (`load_operands` — слепок + родитель одним вызовом); фронт `web/src/plan/SaveDialogs.tsx:1-4, :90-145` (ОДНОШАГОВЫЙ диалог: снимок сверки + «Записать» — ступень «перейти к подтверждению» убрана); `web/src/pages/PlanOutputPage.tsx:246` (`staleCycles`), `:753` (`writeOnce`), `:884-951` `handleStaleConfirm` (`applyFreshOperands` обе оси; перечитка снимка от применённых операндов ДО рендера; авто-доисполнение `writeOnce`; максимум один авто-цикл) | `pytest` → `test_plan_versions.py:1187` `test_stale_409_carries_both_operands` (409 несёт `fresh.capture` И `fresh.load_batch` разом; повтор с обоими операндами → 200 без второго 409), `:559` `test_stale_cycle_fresh_parent_passes_without_second_409` (жив); `npm test` → `toolbarOptions.test.ts:145/:163` (синтез опции версии из `extra`/`fresh_load_batch` ×2); ui-check «stale-409 несёт ОБОИ оси … доводит запись до конца АВТОМАТОМ» + «флоу 2 КЛИКА» ok; смоук applyFreshVersion ok | PASS |
| REQ-6 = П.6 шапка одной строкой | `web/src/plan/Toolbar.tsx:166-276` (компактная тройка w 90/90/110 — `:175/:190/:221`), `:276-295` (стрелки ‹ › + микро-селект «3/4»), `:260-273` (бейдж «Корректировка №X»/«Новый план», полный текст — тултип), `:248-255` («есть свежее» — точка `.fp-fresh-dot`, не плашка), `:318-370` (текст только у «Сохранить N»; глифы ✓/⟲/📄, «Согласовать» — только при `canApprove` `:342`); `web/src/plan/toolbarOptions.ts:128-150` (компакт-метки «vNN ⬤/⬡/файл», «дд.мм чч:мм»); `web/src/plan/screen.css:102-118` (`.fp-wbtn`/`.fp-wmicro`), `:205-216` (`.fp-fresh-dot`) | `npm test` → `toolbarOptions.test.ts:52/:66/:99` (компакт-метки слепка/версии/однострочность — переписаны под П.6, зелёные); ui-check «шапка-форматы» ok; `npm run build` (tsc) чист; контрасты — CSS-комментарии (16,4:1 / 5,0:1), визуально — за человеком (ограничения) | PASS |
| REQ-7 = П.7 числа/golden/смоук/ui-check | `tests/test_plan_versions_golden.py` (докстринг/комментарии 035/П.4 — JSON не переписан, отступление 1); `specs/023-e2-design/design/{prototype.html, smoke.js, ui-check.js}` (+4 смоук-блока, +5 ui-check-шагов) | все шесть команд прогнаны РЕАЛЬНО на `d62799f`, числа сошлись с заморозкой построчно (таблица ниже); составы пересчитаны поимённо дифом: pytest `+4` новых `def test_` (1 переименование — счёт нейтрален), npm `+5` новых `test(` (3 переписаны — нейтрально) | PASS |

## Критерии приёмки из брифа («Как понять, что задача готова»)

| Критерий | Итог | Чем подтверждён |
|---|---|---|
| Список «Базис»: только ⬤ согласованные + «файл»; черновиков нет; дефолт — последний согласованный (вне топ-5); после «Согласовать» версия в списке | PASS | `test_default_basis_agreed_outside_top5`, `test_approve_makes_version_basis_and_default` (зелёные в 1084); смоук basisOptions; ui-check «только эталоны» |
| Выбор базиса с версиями → «Корректировка №X» (последняя версия), входы версии в таблицах; «— новая» → чистый лист | PASS | `test_scoped_inputs_follow_version_not_pair` (дефолт 110 → входы; `version_is_new` → пусто); `saveflow.test.ts:837/:843`; смоук versionScope/parentForNew |
| Смена слепка: черновики и режим не меняются, числа пересчитаны от свежего факта | PASS | `saveflow.test.ts:821` (modeOf — слепок не участвует); `PlanOutputPage.tsx:1274` (`setCaptureId` без гашения); scoped-тест (входы версии на другом слепке) |
| Запись из корректировки: новая версия несёт входы последней версии + новые правки | PASS | `test_correction_accumulates_chain_inputs` (пачки v1 + новая, перенос v1 жив); `buildPlanVersionPayload` (batchIds от scoped-снимка) |
| Сохранение: 2 клика штатно; stale — одна кнопка доводит запись, повторного 409 нет | PASS | `test_stale_409_carries_both_operands` (повтор с обоими → 200); одношаговый `SaveDialogs.tsx` (сверка + «Записать»); ui-check «2 КЛИКА» + «доводит АВТОМАТОМ»; смоук applyFreshVersion |
| Шапка: один ряд; компактная тройка; ‹ чипы › + «3/4»; бейдж короткий; «есть свежее» — точка; текст только у «Сохранить» | PASS | `Toolbar.tsx:166-276` (w 90/90/110, стрелки, микро-селект, бейдж, точка); `toolbarOptions.test.ts:52/:66/:99`; ui-check «шапка-форматы» |
| Числа в заморозке; golden обновлён с объяснением | PASS | сверка чисел — таблица ниже (расхождений нет); golden — JSON прежний, семантика-докстринг обновлён (отступление 1, осознанное, в заморозке) |

## Сверка чисел с заморозкой (`docs/handoff/035-freeze.md`, прогоны на `d62799f`)

| Число | Заморозка | Гейт (2026-12-16) | Итог |
|---|---|---|---|
| pytest | 1084 passed / 0 failed / 0 skipped / 11 deselected (346.15s) | 1084 passed / 0 failed / 0 skipped / 11 deselected (341.92s) | сходится |
| ruff | All checks passed! | All checks passed! | сходится |
| npm test | 136 pass / 0 fail | 136 pass / 0 fail | сходится |
| npm run build | чист (tsc + vite, 23s) | чист (tsc + vite, 23.30s, exit 0) | сходится |
| smoke | ok: 697 / fail: 0 + 8 строк — PASS | ok: 697 / fail: 0 — PASS; 8 строк: scopeInputs ×2, versionsUnderBasis, applyFreshVersion, basisOptions, modeOf, versionScope, parentForNew | сходится |
| ui-check | 60 steps / fails: 0 | 60 steps / fails: 0, exit 0 | сходится |
| состав pytest | 1084 = 1080 + 4 (plan_versions +2, planning_screen +2; scoped-032 переписан — нейтрально) | пересчитано дифом: `+4 def test_` (stale_409_carries_both_operands, correction_accumulates_chain_inputs, default_basis_agreed_outside_top5, approve_makes_version_basis_and_default), `−1/+1` переименование scoped-теста ✓ | сходится |
| состав npm | 136 = 131 + 5 (saveflow +3, toolbarOptions +2; 3 меточных переписаны — нейтрально) | пересчитано дифом: `+5 test(` (modeOfVersion, versionScopeParams, parentForNewVersion + extra-синтез ×2), `−3/+3` переписаны меточные ✓ | сходится |
| состав ui-check | 60 = 55 + 5 шагов 035 | 5 шагов 035 в выводе (шапка-форматы, список базисов — только эталоны, чистый старт, stale обе оси + доводение, флоу 2 клика) ✓ | сходится |

`skip` — 0; `deselect 11` — маркер slow (живая БД), назван в заморозке. Расхождений чисел нет.

Отступления брифа (заморозка, «ОТСТУПЛЕНИЯ») — проверены и приняты как осознанные: (1) golden JSON
не переписан — состав `[9, 12]` структурно идентичен, обновлена семантика-докстринг (REQ-7);
(2) stale-автоцикл identity-грань: применённая из 409 версия — черновик под чужим базисом, вне
`versions_under` → identity NULL при родителе = применённая версия (`PlanOutputPage.tsx:920-921`)
— грань записана, опция версии синтезируется из `extra` (тесты `toolbarOptions.test.ts:145/:163`);
(3) «Согласовать» — только при `canApprove` (`Toolbar.tsx:342`), файловым тултип-статус не ставится.
Диагноз двойного stale-цикла из заморозки подтверждён кодом: обе проверки (`check_fresh_capture` +
`check_fresh_load_batch`) до 035 поднимали отказ по-одному (`writer.py` до дифа), 409 нёс одну ось;
после — `check_fresh_operands` собирает обе (`writer.py:265-338`), оба caller'а переведены
(`screen_version.py:599`, `writer.py:488`).

## Что обязан перепроверить человек

- Живой контур: сохранение за 2 клика; ОДИН stale-цикл с доведением записи автоматом (кейс
  «слепок + родитель устарели разом»); «Согласовать» → версия в списке «Базис» и дефолт
  переезжает; переоткрытие экрана — дефолт находится (дефект 8); «— новая» гасит черновики
  (дефект 3c); запись в корректировке несёт накопленные правки (дефект 6).
- Визуально на собранном экране: шапка одним рядом на целевых ширинах, контрасты точек ≥3:1 и
  текста ≥4,5:1, читаемость компакт-меток «vNN ⬤/⬡/файл» и «дд.мм чч:мм».
- MR открывает оператор (гейт verify — PASS на `d62799f`; гейт review по брифу — отдельный прогон).

## Архив

нет (круг 1).

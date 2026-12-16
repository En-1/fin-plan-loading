# Вердикт гейта — фича `036` «волна приёмки 035: запись от выбранной версии, шапка, нулевые черновики»

> Канон — `standarts/templates/gate-verdict-template.md`; при расхождении главнее канон.

## Круг 1 — АКТУАЛЬНЫЙ ВЕРДИКТ

verdict: **PASS**
commit: `9c8a6aa` (прогон — на рабочем дереве `b0675bd` = `9c8a6aa` + заморозка-документ; код идентичен `9c8a6aa`)
base: `1dda144`
предыдущий круг: нет (круг 1)
gate: `/speckit-verify` → субагент `verify` (GLM-5.3 · medium), **один** прогон, без перезапусков
run: `2026-12-16`, область — инкремент `1dda144..9c8a6aa` (оба конца — SHA)
вне предмета: посторонних коммитов в диапазоне нет — ровно два кодовых: `fdff2f9` (П.1: REQ-1 сервер +
REQ-2 фронт) + `9c8a6aa` (П.2-П.3: REQ-3, REQ-4, REQ-5); коммит заморозки `b0675bd` — документ, идёт
после `9c8a6aa` и в диапазон не входит
suite: `1083 passed / 0 failed / 0 skipped / 11 deselected` — команда
`.venv/Scripts/python -m pytest -q` (345.75s, полный прогон гейтом, вывод в файл); точечно тронутые
`tests/test_plan_versions.py tests/test_declared_inputs_write.py` → `73 passed` (21.54s);
`.venv/Scripts/python -m ruff check src tests` → All checks passed!; `cd web; npm test` →
139 pass / 0 fail; `cd web; npm run build` → чист (tsc --noEmit + vite build, 22.64s);
`node specs/023-e2-design/design/smoke.js` → ok: 697 / fail: 0 + 9 строк
(scopeInputs ×2 — 032; versionsUnderBasis — 034; applyFreshVersion — актуализация 036/П.1;
basisOptions, modeOf, versionScope, parentForNew — 035; versionHasFresher — новый блок 036/П.2) —
PASS; `node specs/023-e2-design/design/ui-check.js` → 63 steps / fails: 0

Наблюдательные скрипты плагина (`--gate`, CLI): `task-spec-complete.mjs` (бриф 036) — **«БРИФ
НЕПОЛОН: нет шапки „Номер окна“»** (см. must_fix); `process-set-budget.mjs` — пусто;
`posttool-check.mjs` по всем 18 файлам инкремента — пусто (конфига `.agents/posttool-check.json` нет,
молчание — норма). По контракту гейта «БРИФ НЕПОЛОН» не блокирует вердикт сам (PostToolUse-хук
наблюдательный, до исполнителя не дошёл), но обязан быть устранён до MR — см. must_fix.

### Ограничения утверждения

- `deselect 11` — маркер `slow` (живая БД не поднимается), состав неизменен с 029; `skip` — 0.
- МИГРАЦИЙ НЕТ (бриф, «Ограничения»): `src/db/` и миграционный слой в инкременте отсутствуют —
  схема не тронута, накат не требуется.
- READ-путь `planning_screen.py` в инкременте не тронут (проверено `git diff --name-only` — 18
  файлов, роутера витрины нет) — READ-грани брифа соблюдены без прогонов.
- Смоук/ui-check гоняются на чистых функциях прототипа (DOM-модель), не на web-сборке: стыковку
  `api.ts` ↔ снимок/payload ловит только `npm run build` — прогнан, чист. Прототип-функции —
  аналоги web-правил (applyFreshVersion↔applyFreshOperands, versionHasFresher↔versionHasFresher) —
  сверено по коду.
- Поведение самой страницы (`handleStaleConfirm`, `commitCorr`/`commitTrf` в `PlanOutputPage.tsx`)
  покрывается НЕ компонентным тестом (компонентных тестов страницы в базе нет и не было), а чистыми
  функциями `saveflow.ts`/`drafts.ts`/`toolbarOptions.ts` + прототип-сценариями ui-check/smoke;
  живой e2e на контуре остаётся проверке владельца.
- Контрасты REQ-4 пересчитаны гейтом формулой WCAG: `--fp-ok` `#257a35` на `#fff` — 5,4:1, на
  подсвеченной строке дропдауна `--fp-m-blue-bg` `#e7f5ff` — 4,8:1; `--fp-danger` `#c92a2a` на
  `#fff` — 5,5:1 — все ≥ 4,5:1. Визуальная проверка на собранном экране — за человеком.
- Числа полного pytest сняты гейтом на рабочем дереве `b0675bd` (код = `9c8a6aa`); состав набора
  дополнительно подтверждён `pytest --collect-only` → `1083/1094 collected (11 deselected)`.

## must_fix

`docs/task-specs/036-acceptance-wave-035.task-spec.md:3` — бриф несёт шапку «**Окно: 036.**», а
скрипт `task-spec-complete.mjs` (REQUIRED, строка 49) требует «**Номер окна:**» — как у брифов 034/035.
Замечание наблюдательного хука до исполнителя не дошло (PostToolUse — наблюдательный), поэтому
попало в вердикт. Документ, не код: однострочная правка шапки до MR (устраняется владельцем/сессией
в волне правок review или отдельным docs-коммитом до MR); функционального эффекта нет.

## should_fix

пусто.

## nit

1. `web/src/plan/screen.css:257-259` — дубль ЗНАЧЕНИЙ токенов (`--fp-ok: #257a35`,
   `--fp-null: #5c5f66`, `--fp-m-blue-bg: #e7f5ff`) на контейнер `.fp-capopt`: опции селекта
   рендерятся в первом портале дропдауна Mantine вне `.fp-screen`, где корневые токены не
   определены. Осознанно (отступление 3 заморозки, комментарий в CSS) — но при будущей смене
   палитры значения разойдутся без сигнала. Следить при правках палитры.

## deferred

пусто (новых отложенных нет; known-edge `client_ref` (months/ost_assign) и should 2 review-035 —
уже в `docs/backlog.md`, по брифу в волну не входят).

## Правки после `PASS`

пусто.

## Трасса REQ (бриф `docs/task-specs/036-acceptance-wave-035.task-spec.md`)

| REQ | Код (путь:строка) | Проверка (команда + результат) | Итог |
|---|---|---|---|
| REQ-1 = П.1 сервер: свежесть записи — только слепок, «основа-версия» из экранных путей записи УШЛА | `src/app/planning/screen_version.py:595-596` — `load_operands` (POST /planning/versions): `load_load_batch(parent_batch_id)` = 422-валидация существования родителя + `check_fresh_capture(session, capture)` — ТОЛЬКО ось слепка; `src/app/declared_inputs/writer.py:497` — `publish_declared` (POST /declared-inputs/load): `check_fresh_operands(session, captures, {})` — ось load_batch ПУСТА у единственного прод-вызова; `writer.py:199-227` `find_fresher_load_batch` — вызовы ТОЛЬКО внутри `writer.py` (`:249` check_fresh_load_batch, `:298` check_fresh_operands), оба не в экранных путях (grep по всему `src/`: `check_fresh_operands` зовётся 1 раз — `:497` с `{}`; `check_fresh_load_batch` из прод-кода не зовётся вовсе) | `pytest` → `test_plan_versions.py:480` `test_write_from_nonlatest_version_passes` (родитель 100 при свежей версии 101 той же оси → 200, созданная несёт родителя 100, identity — цепочки), `:1142` `test_stale_409_capture_axis_only` (409 несёт `fresh.capture`, `fresh.load_batch is None`; повтор с применённым слепком при прежнем родителе 100 → 200, родитель не подменён), `:559` `test_rejects_missing_parent` (422 — валидация родителя жива); `test_declared_inputs_write.py:518` `test_write_from_nonlatest_load_batch_passes` (строки пачки от 12 при свежей 13 → 200, row_count 1). Удалён `test_stale_cycle_fresh_parent_passes_without_second_409` — цикл по оси версии непроизведим (законное −1 счёта) | PASS |
| REQ-2 = П.1 фронт: запись от выбранной версии без подмены | `web/src/plan/saveflow.ts:66-79` — `applyFreshOperands`: `versionId: selection.versionId` (`:75` — НЕ подменяется), `captureId: capture` (`:76`); `web/src/pages/PlanOutputPage.tsx:925-940` — `handleStaleConfirm`: `setCaptureId(sel.captureId)` (`:929`), `setVersionId`/`setUserPickedVersion` из 409-ветки УДАЛЕНЫ — запись от не-последней версии несёт родителя/identity/входы выбранной; `web/src/plan/SaveDialogs.tsx:291` (заголовок «409 · свежий слепок»), `:323-332` (кнопка «Обновить слепок и переподтвердить», строка «Версия» из таблицы убрана) | `npm test` → `saveflow.test.ts` 4 теста 036/П.1: load_batch из 409 игнорируется (versionId не меняется), выбор стабилен, слепок применяется, «Базиса» в выборе нет — зелёные (139/0); `pytest` → `test_plan_versions.py:1208` `test_correction_accumulates_chain_inputs` (расширен: запись от v2 при существующем v3 → 200, identity = цепочки v2, родитель = v2, входы = corr/trf/second + новая пачка — БЕЗ входов v3; витрина от записи: 40.000, перенос жив); смоук «applyFreshVersion (036/П.1): СЛЕПОК переключается, Версия остаётся» ok; ui-check «409 · свежий слепок … Версия остаётся v4 (не подменяется)» ok | PASS |
| REQ-3 = П.2 фронт: мягкая точка «Есть свежая версия», без новых запросов | `web/src/plan/toolbarOptions.ts:97-107` — `versionHasFresher` (чистая функция от `versions_under` СНИМКА: null-выбор/пустой список/выбранной нет в списке → false; строго `loaded_at >`); `web/src/pages/PlanOutputPage.tsx:481-485` (`versionFresh` — useMemo от снимка, fetch нет), `:1310` (prop в Toolbar); `web/src/plan/Toolbar.tsx:216-229` — точка `.fp-fresh-dot` `data-tip="Есть свежая версия"`; `web/src/plan/screen.css:208` (`.fp-fresh-dot`) | `npm test` → `toolbarOptions.test.ts:92` (не-последняя → true; последняя/«— новая»/пусто/вне списка/равные loaded_at → false) — зелёный; смоук «versionHasFresher (036/П.2)» ok; ui-check «точка „Есть свежая версия“ при НЕпоследней; гаснет на последней и „— новая“» ok | PASS |
| REQ-4 = П.2 фронт: косметика шапки | (а) одна строка + ellipsis: `web/src/plan/Toolbar.tsx:118-140` (`renderVersionOption` — текст в `span`, статус-точка рядом, Базис `:186`/Версия `:201` через него; Слепок `:246-260` — `span` в `.fp-capopt`), `web/src/plan/screen.css:252-268` (`.fp-capopt`: `white-space: nowrap`, `.fp-capopt > span:first-child` — `text-overflow: ellipsis`); (б) согласованность зелёная: `screen.css:147-148` (`.fp-dot-s.agreed` — `color: var(--fp-ok)`) + `Toolbar.tsx:362-371` «Согласовать» outline `var(--fp-ok)`; (в) `Toolbar.tsx:362-371`; (г) `Toolbar.tsx:374-386` «Отменить» — ✕, outline `var(--fp-danger)` `:382-384`; (д) `Toolbar.tsx:271-272` тултип «Есть свежий слепок» | `npm run build` (tsc) — чист; `npm test` 139/0; контраст формулой гейта: `#257a35` на `#fff` 5,4:1 / на `#e7f5ff` 4,8:1, `#c92a2a` на `#fff` 5,5:1 ≥ 4,5:1 (литералов мимо токенов в компонентах нет — `Toolbar.tsx:369/:382` через `var(--fp-ok)`/`var(--fp-danger)`; дубль значений в portal-CSS — отступление 3, nit 1); ui-check «036/П.2 (REQ-4г/д): „Отменить“ — ✕ КРАСНАЯ (btn-danger); тултип точки свежести — „Есть свежий слепок“» ok | PASS |
| REQ-5 = П.3 фронт: нулевые черновики гасятся | `web/src/plan/drafts.ts:94-109` — `putCorrectionDraft(d, …, savedValue)`: `r2(value) === r2(saved)` → `removeCorrectionDraft` (черновика нет); `:173-182` `savedTransferMass` (сохранённая масса пары); `:188-206` — `putTransferDraft(…, savedMass)`: итог = сохранённому → черновик пары гасится; `web/src/pages/PlanOutputPage.tsx:593/:706` (commitCorr/submitCorrForm передают `draftBase`), `:618/:748/:761` (transfer-пути передают `savedTransferMass`); `draftCount` не растёт, «Сохранить» остаётся неактивной при 0 | `npm test` → `drafts.test.ts:69` (корректировка «вернул как было»: ввод 9000 = 8500 → счётчик 0; дробный r2-шум; соседний ключ без сохранённого — кладётся) и `:94` (перенос: масса = сохранённой пары → гасится; другой ключ/нет пары — кладётся) — зелёные; ui-check «036/П.3 (REQ-5): правка → вернул как было — черновик гасится, счётчик 0, „Сохранить“ неактивна» ok | PASS |
| REQ-6 = П.4 числа | `tests/{test_plan_versions.py, test_declared_inputs_write.py}`, `web/src/plan/*.test.ts`, `specs/023-e2-design/design/{prototype.html, smoke.js, ui-check.js}` | все шесть команд прогнаны РЕАЛЬНО гейтом на коде `9c8a6aa`, числа сошлись с заморозкой построчно (таблица ниже); составы пересчитаны поимённо дифом: pytest `−1` (`test_stale_cycle_fresh_parent_passes_without_second_409` — цикл по оси версии непроизведим), 3 переименованы/переписаны (счёт нейтрален); npm `+3` новых `test(` (drafts +2, toolbarOptions +1; 4 saveflow переписаны — нейтрально); ui-check `+3` шага 036; смоук `+1` блок (`versionHasFresher`) | PASS |

## Критерии приёмки из брифа («Как понять, что задача готова»)

| Критерий | Итог | Чем подтверждён |
|---|---|---|
| Запись от не-последней версии (не эталона) проходит без 409 и создаёт версию с родителем = X, identity = X, входы = строки входов X + новая пачка | PASS | `test_write_from_nonlatest_version_passes` (родитель 100 при свежей 101; identity цепочки), `test_correction_accumulates_chain_inputs` (v4: родитель/identity = v2, входы = входы v2 + новая пачка, v3 НЕТ) |
| 409 при записи только по несвежему слепку; «Обновить:» применяет свежий слепок, запись завершается; явного 409 больше нет | PASS | `test_stale_409_capture_axis_only` (`load_batch is None`, повтор со слепком при прежнем родителе → 200); grep-трасса REQ-1 (`find_fresher_load_batch` вне экранных путей); ui-check «один цикл, доведение автоматом» |
| У «Версии» мягкая точка «Есть свежая версия» (в списке под эталоном свежее выбранной) — без запросов | PASS | `versionHasFresher` — чистая функция от снимка (fetch нет); `toolbarOptions.test.ts:92`; ui-check REQ-3 (гаснет на последней/«— новая») |
| Шапка: селекты одной строкой (ellipsis); точка/кнопка согласованного зелёная; «Согласовать» зелёная; «Отменить» ✕ красная; тултип «Есть свежий слепок»; контраст ≥4,5:1 | PASS | CSS/TSX-трасса REQ-4 (токены `--fp-ok`/`--fp-danger`); контраст формулой 5,4/4,8/5,5:1; ui-check REQ-4г/д; `npm run build` чист |
| Нулевые черновики: правка → вернул как было → записи нет, draftCount не растёт, «Сохранить» неактивна | PASS | `drafts.test.ts:69/:94` (счётчик 0); ui-check REQ-5 («Сохранить 0» + disabled, маркер погас) |
| Все шесть проверок зелёные, числа совпали, skip назван | PASS | таблица ниже (расхождений нет); skip 0; deselect 11 = slow (живая БД), назван |

## Сверка чисел с заморозкой (`docs/handoff/036-freeze.md`, прогоны на `9c8a6aa`)

| Число | Заморозка | Гейт (2026-12-16, код `9c8a6aa`) | Итог |
|---|---|---|---|
| pytest | 1083 passed / 0 failed / 0 skipped / 11 deselected (341.37s) | 1083 passed / 0 failed / 0 skipped / 11 deselected (345.75s, полный прогон) | сходится |
| ruff | All checks passed! | All checks passed! | сходится |
| npm test | 139 pass / 0 fail | 139 pass / 0 fail | сходится |
| npm run build | чист (tsc + vite, 24.85s) | чист (tsc + vite, 22.64s, exit 0) | сходится |
| smoke | ok: 697 / fail: 0 + 9 строк — PASS | ok: 697 / fail: 0 — PASS; 9 строк: scopeInputs ×2, versionsUnderBasis, applyFreshVersion, basisOptions, modeOf, versionScope, parentForNew, versionHasFresher | сходится |
| ui-check | 63 steps / fails: 0 | 63 steps / fails: 0, exit 0 | сходится |
| состав pytest | 1083 = 1084 (база 035) − 1 + 0; 3 переписаны | `--collect-only` → 1083/1094 (11 deselected); диф: −1 `test_stale_cycle_fresh_parent_passes_without_second_409`, 3 переименованы (`stale_basis_409`→`write_from_nonlatest_version_passes`, `stale_load_batch_rejected_with_fresh_operand`→`write_from_nonlatest_load_batch_passes`, `stale_409_carries_both_operands`→`stale_409_capture_axis_only`) ✓ | сходится |
| состав npm | 139 = 136 + 3; 4 saveflow переписаны | диф: `+3 test(` (drafts.test.ts ×2 «вернул как было», toolbarOptions.test.ts ×1 versionHasFresher), 4 saveflow-теста переписаны на 036/П.1-семантику ✓ | сходится |
| состав ui-check | 63 = 60 + 3 шага 036; 3 шага 035/034 переписаны | 3 новых шага 036 в выводе (REQ-5 нулевые черновики; REQ-4г/д ✕ красная + «Есть свежий слепок»; REQ-3 точка «Есть свежая версия»); stale-шаги 034/035 переписаны под одну ось ✓ | сходится |

`skip` — 0; `deselect 11` — маркер slow (живая БД), назван в заморозке. Расхождений чисел нет.

Отступления брифа (заморозка, «ОТСТУПЛЕНИЯ», 4 шт.) — проверены гейтом и приняты как осознанные и
задокументированные: (1) ось «основа-версия» убрана из ОБОИХ экранных эндпоинтов записи (не только
POST /planning/versions, но и строки пачек POST /declared-inputs/load с `parent_batch_id`) — иначе
пачка 409-ила бы по версии, а запись версии нет; существование родителя осталось 422-валидацией
(writer.py:170-177, screen_version.py:595) — консистентно с REQ-1 («свежесть записи — только
слепок»); (2) 201 → 200 + `body.created=true` — контракт 034/035, тесты (`:480`, `:1142`) проверяют
200; (3) REQ-4б: вместо «точка с белой окантовкой» — outline-кнопка `--fp-ok` + дубль токенов на
`.fp-capopt` (Mantine-портал вне `.fp-screen`, заливка перебивала стили) — контраст соблюдён
(4,8:1 на подсвеченной строке); (4) REQ-5: логика в `web/src/plan/drafts.ts`
(`putCorrectionDraft`/`putTransferDraft`/`savedTransferMass`), `PlanOutputPage` только передаёт
`savedValue` — функции черновиков живут в drafts.ts, место корректное.

Ограничения брифа — соблюдены: `client_ref`-формула не тронута (дифф `saveflow.ts` — один hunk
`applyFreshOperands` `:53-79`, блок `client_ref` `:182-209` вне диффа); метка пары (базис, слепок)
на пачке жива (тест «032/П.1 (наследие): метка — всегда ПОЛНАЯ пара» зелёный в 139; серверный
писатель пачки вне `check_fresh` не менялся); READ-путь `planning_screen.py` не тронут; миграций
нет.

## Что обязан перепроверить человек

- **must_fix до MR:** шапка брифа `docs/task-specs/036-acceptance-wave-035.task-spec.md:3` —
  «**Окно: 036.**» заменить на «**Номер окна:** 036 …» (формат 034/035, REQUIRED скрипта
  `task-spec-complete.mjs`); документ, код не трогать, после правки повторить наблюдательный скрипт
  (должен замолчать).
- Живой контур: кейс №27 — запись от выбранной НЕ-последней версии без 409, созданная версия несёт
  родителя = выбранной (не голову оси); 409 только при несвежем слепке, «Обновить слепок и
  переподтвердить» доводит запись за ОДИН цикл без подмены «Версии»/«Базиса»; точка «Есть свежая
  версия» у «Версии»; «правка → вернул как было» — бейдж «Сохранить 0», кнопка неактивна; шапка —
  опции одной строкой с ellipsis, «Согласовать» зелёная, «Отменить» ✕ красная, тултипы «Есть свежий
  слепок»/«Есть свежая версия».
- Визуально на собранном экране: контрасты зелёного/красного ≥4,5:1 (посчитаны формулой: 5,4/5,5:1
  на `#fff`, 4,8:1 зелёного на подсвеченной строке дропдауна), переносимость шапки на целевых
  ширинах.
- Гейт review по брифу — отдельный прогон (`/speckit-review`, [Δ] write-путь); MR открывает
  оператор (verify — PASS на `9c8a6aa`).

## Архив

нет (круг 1).

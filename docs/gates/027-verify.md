# Вердикт гейта — фича `027` «Э2-2 „Сохранить“: запись версии плана из экрана»

## Круг 1 — АКТУАЛЬНЫЙ ВЕРДИКТ

verdict: **PASS**
commit: `462fac9`
base: `7109738`
предыдущий круг: нет — первый прогон
gate: `/speckit-verify` → субагент-гейт (verify), **один** прогон, без перезапусков
run: `2026-12-01`, область — инкремент `7109738..462fac9` (2 коммита, 25 файлов, 4546+/125−; заморозка — следующий коммит `4c62150`, вне инкремента)
вне предмета: нет — оба коммита по предмету (`1b0a05c` П.1–П.5 + REQ-7 + REQ-8 сервер; `462fac9` П.6 фронт saveflow)
suite: `944 passed / 0 failed / 0 errors / 0 skipped` — команда
`.venv/Scripts/python -m pytest -q` (485.63 с; `11 deselected` — маркер slow, вне
гейтящего набора); `.venv/Scripts/python -m ruff check src tests` — All checks
passed; `web/` `npm test` — 80 pass / 0 fail / 0 skipped; `web/` `npm run build` —
чист (tsc --noEmit + vite build, 48.97 с); `node specs/023-e2-design/design/smoke.js`
— 697 ok / 0 fail, PASS; `node specs/023-e2-design/design/ui-check.js` — 41 шаг /
0 ошибок, exit 0

Числа совпали с заморозкой `docs/handoff/027-freeze.md` один в один:
944 = 912 (база 026) + 32 (22 `test_plan_versions.py` + 7
`test_migration_0016_plan_version.py` + 2 `test_plan_versions_golden.py` + 1
`test_planning_formulas_golden.py`; `test_planning_screen.py` 17→17 — адаптация
контракта `batch_id` без новых тестов); 80 = 72 + 8 (`saveflow.test.ts` 17→22,
+5; `rollupParity.test.ts` +3). Время прогона отличается (485.63 с против
707.44 с, 48.97 с против 55.88 с) — загрузка машины, состав тот же.

Наблюдательные скрипты standards-hooks (CLI-режим `--gate`; PostToolUse-замечания
разработки модель не видела — здесь их видит родительская сессия):

- `node .agents/plugins/standards-hooks/scripts/task-spec-complete.mjs --gate .
  docs/task-specs/027-e2-2-save.task-spec.md` → **«БРИФ НЕПОЛОН: нет шапки
  „Номер окна“»** (бриф использует `**Окно:**`; канон шаблона
  `templates/task-spec.md` и брифы 024–026 — `**Номер окна:**`). Файл закоммичен
  в базовом коммите `7109738`, вне инкремента → must_fix №1 (до MR, docs-only).
- `node .agents/plugins/standards-hooks/scripts/process-set-budget.mjs --gate .`
  → пусто (чисто).
- `node .agents/plugins/standards-hooks/scripts/posttool-check.mjs --gate .
  <25 файлов инкремента>` → пусто (конфига `.agents/posttool-check.json` нет —
  норма).

### Ограничения утверждения

- Серверные интеграционные тесты — in-memory SQLite, не MS SQL (грабля «SQLite не
  воспроизводит MS SQL»): живая запись версии из экрана — прогоном после деплоя
  (заморозка «НЕ СДЕЛАНО», осознанно; контурный лимит plan-output ≤ 3 версии,
  вести 2–3 записями).
- `11 deselected` — маркер slow (нагрузочные), состав как у 024/025/026, отдельная
  команда `pytest -m slow`; `skip` — 0.
- Смоук/ui-check — самотест ПРОТОТИПА 023 (эталон ФД §4/r2); прототип в инкременте
  не менялся — прогоны подтверждают стабильность эталона, не новый код. Кейсы
  П.1–П.6 закрыты серверными pytest и npm-тестами.
- Паритет свёртки сервер/фронт — на ОБЩИХ фикстурах из золотых групп
  (00001/00002); поведение на серебре/скрытых группах не покрыто фикстурами — см.
  deferred.
- Миграция 0016 применена на тестовой схеме (SQLite), DDL-компиляция под
  `mssql.dialect()` — тестом; накат на копии MS SQL и деплой — человек (runbooks).

## must_fix

1. `docs/task-specs/027-e2-2-save.task-spec.md:3` — шапка `**Окно:**` вместо
   канонической `**Номер окна:**` (замечание хука `task-spec-complete.mjs`;
   шаблон `templates/task-spec.md`, брифы 024–026 канон соблюдают). Бриф вне
   продуктового инкремента (коммит `7109738` — база); правка — переименование
   строки шапки, docs-only, до MR. Продуктовый код не затрагивает, REQ не касается.

## deferred

- Канон видимости групп не доходит до write-пути сервера: `load_operands`
  (`src/app/planning/screen_version.py:508-617`) не задаёт `ScreenOperands.gold`
  и не фильтрует скрытые группы 00000/00008/00009 (фильтр есть только во фронте
  `web/src/plan/model.ts:32,139-141,150`). На слепке с серебром/скрытыми группами
  версия получит строки «Итого» и строки снимка сверки, которых нет в
  предпросмотре; снимок шире «золото-групп», заявленных текстом заморозки и
  докстрингов (`models.py` PlanBalanceSnapshot «по золото-группам (В4)»,
  `0016_plan_version.py:13-14`; фактическое поведение — все группы операндов:
  `formulas.py:313`, `screen_version.py:680` дефолтят пустой `gold` на все
  группы; фронт в проде передаёт `gold: goldGroups` — `model.ts:239`).
  Фикстуры паритета/интеграций — только золотые группы, поэтому тесты зелёные.
  → `docs/backlog.md` (видимость групп в write-пути; кандидат окна 028).
- Заморозка (П.6) называет `PlanVersionConflictError` (`api.ts`) — код осознанно
  переиспользует `DeclaredConflictError` (`web/src/api.ts:734-741`, докстринг
  объясняет: коды и форма тела 409 те же, экрану ветки stale/conflict нужны
  одинаково для обеих записей saveflow). Расхождение текст↔код, поведение
  корректно. → поправить формулировку заморозки при следующем касании документа
  (не работа кода).

## Правки после `PASS`

пусто

## Трасса REQ → код → проверка

Урок 026 закрыт по построению трассы: свёртка сервера реально используется
эндпоинтом записи (`plan_versions.py:116` → `publish_plan_version` →
`compute_rollup` `screen_version.py:918,931`, импорт `formulas.py:54-66`), паритет
с фронтом держится тестами ОБЕИХ сторон на одной фикстуре; докстринги «точный
порт» подтверждены числами.

| REQ | Код (путь:строка) | Проверка (команда + результат) | Итог |
|---|---|---|---|
| **REQ-1** (П.1) `POST /planning/versions`: payload операндов-ссылок (`client_ref`, `capture_id`, `basis_batch_id` nullable, `declared_batch_ids[]`, `plan_identity`, `comment` ≤500); итог считает СЕРВЕР от операндов; fresh-проверки; две части (`PlanOutputFact`: реальные коды направлений / сентинел «Итого»); статус «черновик»; идемпотентность; 409 stale с `fresh_operands`; транзакция «всё или ничего» | `src/app/routers/plan_versions.py:39-77` (форма), `:101-133` (POST; 422/409-маппинг); `src/app/planning/screen_version.py:900-1010` (`publish_plan_version`: fresh-проверки `:559-562` — переиспользование `check_fresh_capture`/`check_fresh_load_batch` из `app/declared_inputs/writer.py:177-232`, экспорт без дубля; свёртка `compute_rollup` `:918,931`; единая транзакция batch→строки→заголовок→входы→снимок `:941-966`; гонка — UNIQUE в СУБД, IntegrityError→`_resolve_existing` `:967-982`); `build_plan_version_payload` `:623-722` (план заказов реальные коды `:651-661`, план выпуска «Итого» `:662-677`, статус draft `:716`); `src/app/main.py:103-110` (роутер + гард `Depends(current_user)`); `src/db/models.py` PlanVersion (`client_ref` UNIQUE) | `pytest -q` → 944: happy-path `test_plan_versions.py:242-340` (обе части + операнды + набор входов + снимок, статус draft); идемпотентный повтор — 200 той же версией, счётчики таблиц не изменились `:346-363`; тот же `client_ref` с другим телом — 409 `client_ref_conflict` `:366-382`; stale capture/basis — 409 `stale_basis` с `fresh_operands.capture`/`.load_batch`, регистр не тронут `:388-451`; годовой фолбэк `:564-618`; 401 без токена `:235-239`. Числа golden пересчитаны руками (см. REQ-8) | **PASS** |
| **REQ-2** (П.2) статус «черновик»/«согласованный» + эндпоинт согласования (идемпотентен, только живой черновик); список версий снимка с полями селекта | `src/app/routers/plan_versions.py:136-164` (approve: 404 не найдена / 422 вычищена / 200); `src/app/planning/screen_version.py:1013-1058` (повтор идемпотентен `:1033-1040`, строки не меняются, purged→422 `:1041-1044`); `src/app/routers/planning_screen.py:481-508` (`_basis_versions`: 5 последних оперативных, LEFT JOIN заголовка), `:130-143` (`_version_to_jsonable`: метка слепка `capture_id` через `_batch_to_jsonable:118-127`, дата, `plan_status`/`plan_identity`/`plan_comment`) | `pytest -q` → 944: `test_approve_draft_then_idempotent` `:620-650` (agreed, повтор `approved:false`, счётчики строк неизменны); 404 `:653-658`; purged 422 `:660-685`; поля списка в снимке `:740-784` (файловые версии — NULL-поля заголовка) | **PASS** |
| **REQ-3** (П.3) identity цепочки: с `plan_identity` — новая версия того же плана; без — новый план (генерит сервер); список группируется | `src/app/planning/screen_version.py:767-769` (`gen_identity` — uuid), `:924,929` (тело несёт — корректировка; нет — новый), `:838` (identity сличается только когда тело его несёт); `src/db/models.py` `ix_plan_version_identity` | `pytest -q` → 944: `test_correction_with_identity_new_version_same_plan` `:687-734` — две версии с общей identity (обе в `basis.versions`), запись без identity — новый `plan_identity`; идемпотентный повтор «без identity» наследует записанную | **PASS** |
| **REQ-4** (П.4) служебная таблица снимка сверки, запись при каждом «Сохранить»: месяц × группа × ΔЗаказы × ΔВыпуск × расхождение × статус разборки | `src/app/planning/screen_version.py:679-697` (снимок при каждой записи: строки со 2-го месяца, `disposition_status="open"`); `src/db/models.py` PlanBalanceSnapshot (PK version_id+period+group, FK `dict_analytic_group`, CHECK open/resolved); `migrations/versions/0016_plan_version.py:146-173` | `pytest -q` → 944: содержимое на фикстуре с расхождением — `test_plan_versions.py:322-340` (`EXPECTED_BALANCES`: Δ и расхождение по рук. расчёту), golden `test_plan_versions_golden.py:163-176` | **PASS** |
| **REQ-5** (П.5) витрина: параметр `capture_id` (422 на несуществующий/не-summary); список 5 последних слепков `grain=summary` со счётчиком планов; `declared_current.batch_id` | `src/app/routers/planning_screen.py:522-524,538-559` (селект слепка, 422), `:173-216` (`_capture_list`: 5 последних, `plan_count` по `load_batch.capture_id`), `:301-...` (`declared_current`/`transfers` несут `batch_id` `:353`), `_basis_versions:481-508` | `pytest -q` → 944: селект слепка снимком `:790-817`; 422 unknown/не-summary `:819-848`; список ≤5 `:849-874`; счётчик планов до/после записи `:740-776`; `batch_id` строк — `tests/test_planning_screen.py:405-430` (17→17, контракт расширен); дубликатов строк нет `:875+` | **PASS** |
| **REQ-6** (П.6) saveflow: «Сохранить» пишет входы, затем версию; повтор — «версия уже существует»; 409 stale — диалог «Обновить и переподтвердить»; откаты несут `reverts_batch_id`; клиентский API | `web/src/plan/saveflow.ts:402-433` (`buildPlanVersionPayload`: операнды-ссылки + срез, плановых чисел НЕТ — итог считает сервер), `:303-306` (`reverts_batch_id` — поле одно на пачку), `:445-451` (баннер «уже существует»); `web/src/pages/PlanOutputPage.tsx:486-545` (submitSave: входы → версия одним `client_ref`; 409 stale → существующий диалог `:515-517,542-545`); `web/src/api.ts:742-768` (`postPlanVersion`, 409 разбирается структурно) | `npm test` → 80/0: версия после входов, идемпотентный повтор «уже существует», `reverts_batch_id` `saveflow.test.ts:435-487`, `buildPlanVersionPayload` `:492-536` (отказ без слепка/рассинхрон замков); смоук 697/0, ui-check 41/0 (сохранение: шаги, повтор, stale — не краснеют) | **PASS** |
| **REQ-7** (П.1–П.4, схема) миграция `0016_*`: три таблицы, без бэкфилла; литералы CHECK синхронны моделям; стиль и ловушки (id ≤ 32, DATETIME2/SYSDATETIME, downgrade с guard) | `migrations/versions/0016_plan_version.py` — `revision="0016_plan_version"` (17 симв. ≤ 32), таблицы `:65-173`, CHECK-константы `:50-52`, `created_at` DATETIME2+SYSDATETIME `:96-100`, downgrade guard до DDL `:54-62,176-182` (живые версии → RuntimeError, не тихий DROP); только CREATE — грабля 10635 не применима | `pytest -q` → 944: `test_migration_0016_plan_version.py` — 7 тестов: колонки `:147`, инварианты CHECK `:210`, цикл upgrade→downgrade→upgrade `:260`, guard ДО DDL при живых версиях `:284`, компиляция литералов и CREATE под `mssql.dialect()` `:306-328`, тройная сверка литералов↔models `:329+` | **PASS** |
| **REQ-8** (сквозное) golden write-payload записи + паритет серверной свёртки с фронтовым предпросмотром на общих фикстурах | `src/app/planning/formulas.py:237-339` (`compute_rollup`: ЕщеЗаяв `:212-234` c влитием M0+M1 `:229-233`, ПланНовый `:257`, ПлановыйВыпуск `:293`, `r2`=`floor(x+0.5)` — порт `Math.round`, НЕ half-away `:36-39`, перенос X−/X+1+ `:197-209`, остатки единым пулом месяц отнесения `:267-292`); `tests/golden/plan_version_write_payload.json`; `tests/golden/screen_rollup_fixture.json` — ОДНА фикстура для `tests/test_planning_formulas_golden.py:99-128` (сервер) и `web/src/plan/rollupParity.test.ts:103-151` (фронт); `src/app/planning/vitrine.py` — общий канон (PQ-маппинг, виды фактов, шкалы) для чтения и записи | `pytest -q` → 944 (golden 2: эталон payload `:126-128` + ручной расчёт `:131-182`) и `npm test` → 80/0 (rollupParity 3) на одной фикстуре. **Ручной пересчёт** мира: ЗУ 100/50, ПП 80/60/40, КМ +10 (янв), перенос 25 (янв→фев), запуск 200−брак 20 (янв), остатки 30, замки [F,T,T], отнесение янв → ПН(ВЭД,00001) 100/50/40, ПВ 185/65, ПН(Розница,00002) 10/−10 (влитие недобора M0+M1), Δбалансы (−50,185,−235)/(−10,−120,110)/(−20,−10,−10)/(10,10,0) — сошлось с golden и `EXPECTED_*` интеграционного теста один в один | **PASS** |

## Архив

нет — первый круг.

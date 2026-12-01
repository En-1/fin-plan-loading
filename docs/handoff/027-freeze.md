# Заморозка и передача — окно 027 «Э2-2 Сохранить: запись версии плана из экрана»

```text
БАЗА: 7109738 (бриф окна — docs/task-specs/027-e2-2-save.task-spec.md, первый коммит)
ФАЗА: реализация, завершена (эта заморозка — вход гейтов verify+review)
SHA: 462fac9 (последний коммит фичи; инкремент 7109738..462fac9 — 2 коммита,
     25 файлов, 4546+/125−; заморозка — коммитом следом)
ТЕСТЫ (полный прогон 01.12 после П.6, один набор = одно число):
  .venv/Scripts/python -m pytest -q -> 944 passed / 0 skipped / 11 deselected
    (707.44 с); SKIP: 0; DESELECT: 11 — маркер slow (нагрузочные), состав как у
    024/025/026, вне гейтящего набора; отдельная команда: pytest -m slow
  .venv/Scripts/python -m ruff check src tests -> All checks passed
  web/: npm test -> 80 pass / 0 fail / 0 skipped (node:test)
  web/: npm run build -> чист (tsc --noEmit + vite build, 55.88 с)
  node specs/023-e2-design/design/smoke.js -> 697 ok / 0 fail, PASS
  node specs/023-e2-design/design/ui-check.js -> 41 шаг / 0 ошибок, exit 0
    смоук/ui-check — самотест ПРОТОТИПА 023 (эталон ФД §4/r2); прототип в
    инкременте не менялся — прогоны подтверждают стабильность эталона; кейсы
    П.1–П.6 покрыты серверными pytest (versions/migration/golden/formulas) и
    npm-тестами (saveflow, rollupParity)
СОСТАВ ЧИСЛА:
  pytest: 944 = 912 (база 026) + 32: 22 (test_plan_versions.py — П.1–П.5:
    happy-path две части+операнды+снимок, идемпотентный повтор, 409
    stale_basis/fresh_operands, 409 client_ref_conflict, согласование
    идемпотентно, корректировка identity, витрина capture_id/422/счётчик,
    declared_current.batch_id) + 7 (test_migration_0016_plan_version.py — REQ-7:
    DDL-компиляция под mssql, литералы↔models, guard и чистый downgrade) +
    2 (test_plan_versions_golden.py — REQ-8: golden write-payload) + 1
    (test_planning_formulas_golden.py — паритет серверной свёртки с
    предпросмотром на общей фикстуре); test_planning_screen.py 17→17 —
    адаптация контракта снимка под П.5, новых не добавляет;
    unit/test_planning_parser.py — правка без новых тестов
  npm test: 80 = 72 (база 026) + 8: +5 (saveflow.test.ts 17→22: версия после
    входов, идемпотентный повтор «уже существует», reverts_batch_id в откатах,
    buildPlanVersionPayload, отказ без слепка/рассинхрон замков) + 3
    (rollupParity.test.ts — новый: паритет свёртки сервер/фронт);
    exportExcel.test.ts — правка существующих, новых нет
СОСТАВ КОММИТА (окно, оба — add+commit+push одной командой):
  1b0a05c П.1–П.5 + REQ-7 + REQ-8 (сервер) · 462fac9 П.6 (фронт saveflow)
  Пути: migrations/versions/0016_plan_version.py; src/app/planning/
  {screen_version.py — write-путь, vitrine.py — общий канон витрины,
  formulas.py — серверная свёртка}; src/app/routers/{plan_versions.py —
  POST /planning/versions и approve, planning_screen.py — снимок П.5};
  src/app/declared_inputs/writer.py (экспорт fresh-проверок для
  переиспользования); src/app/main.py (роутер + гард RequiredUser);
  src/db/models.py (PlanVersion, PlanVersionInput, PlanBalanceSnapshot);
  tests/{golden/plan_version_write_payload.json,
  golden/screen_rollup_fixture.json, test_migration_0016_plan_version.py,
  test_plan_versions.py, test_plan_versions_golden.py,
  test_planning_formulas_golden.py, test_planning_screen.py,
  unit/test_planning_parser.py}; web/src/{api.ts, pages/PlanOutputPage.tsx,
  plan/{SaveDialogs.tsx, mock.ts, rollupParity.test.ts, saveflow.ts,
  saveflow.test.ts, exportExcel.test.ts}}
СДЕЛАНО (по мандату брифа 027, П.1–П.6 ↔ REQ-1..REQ-8):
  П.1 (REQ-1, 1b0a05c) — POST /api/v1/fin-plan/planning/versions: операнды-
    ссылки (capture_id слепок-основа, basis_batch_id NULL — ГФП-фолбэк,
    declared_batch_ids[] набор входов, свёрнутые по max(batch_id) внутри
    набора); итог считает СЕРВЕР (порт фронтовых формул на Decimal, r2-
    квантование — эталон смоука 023; числа фронта не принимаются); две части
    в plan_output_fact: план заказов — реальные коды направлений, план
    выпуска — сентинел «Итого» (группа × месяц); комментарий ≤ 500; статус
    «черновик»; идемпотентность по client_ref (повтор того же тела → 200 той
    же версией; другой ключ тела → 409 client_ref_conflict); 409 stale_basis
    со структурой fresh_operands — переиспользование проверок declared-inputs
    (check_fresh_capture/check_fresh_load_batch); транзакция «всё или ничего»
    (load_batch + строки + заголовок + набор входов + снимок сверки)
  П.2 (REQ-2, 1b0a05c) — POST /planning/versions/{id}/approve: черновик →
    согласованный, идемпотентен, строки версии не меняет; список версий —
    расширение basis.versions снимка (до 5: метка слепка-основы, дата,
    статус, комментарий, identity)
  П.3 (REQ-3, 1b0a05c) — plan_identity: запись с identity → новая версия
    того же плана (обе в списке, группировка), без identity → сервер
    генерирует новый (новый план); семантика режима «слепок = основе» —
    фронт 028, здесь механика
  П.4 (REQ-4, 1b0a05c) — снимок сверки балансов plan_balance_snapshot при
    каждой записи: месяц × золото-группа × ΔЗаказы × ΔВыпуск × расхождение ×
    статус разборки (open/resolved), без UI
  П.5 (REQ-5, 1b0a05c) — витрина: параметр capture_id собирает снимок от
    указанного слепка (422 на несуществующий/не-summary); список 5 последних
    слепков grain=summary со счётчиком планов; declared_current дополнен
    batch_id строк (закрытие отступления 024, backlog-запись снята)
  П.6 (REQ-6, 462fac9) — saveflow: после записи входов «Сохранить» пишет
    версию плана (buildPlanVersionPayload: операнды-ссылки, набор входов,
    срез записи); идемпотентный повтор — баннер «версия уже существует»;
    409 stale — существующий диалог «Обновить и переподтвердить»; откаты
    входов несут reverts_batch_id (backlog-запись от 25.11 закрыта);
    клиентский API postPlanVersion + PlanVersionConflictError (api.ts)
  REQ-7 (1b0a05c) — миграция 0016_plan_version: три новые таблицы, без
    бэкфилла; литералы CHECK — константы модуля, тройная сверка с моделями
    тестом; downgrade с guard (см. схемные решения)
  REQ-8 (1b0a05c + 462fac9) — golden write-payload записи
    (plan_version_write_payload.json: две части + операнды + снимок);
    паритет серверной свёртки с фронтовым предпросмотром на ОБЩИХ фикстурах
    (screen_rollup_fixture.json; серверный pytest + фронтовый
    rollupParity.test.ts)
СХЕМНЫЕ РЕШЕНИЯ (бриф: «выбранное — зафиксировать в заморозке»):
  - НОВАЯ таблица plan_version, не расширение LoadBatch: status у load_batch —
    аудит исхода ЗАГРУЗКИ (вторая роль запрещена докстрингом модели), client_ref
    у файловых версий не бывает. Экранная запись создаёт load_batch-строку с
    сентинелом источника; строки версии — обычный plan_output_fact через
    load_batch (UNIQUE(load_batch_id): один заголовок на версию строк) —
    регистр и пиннинг ретенции НЕ различают экранную и файловую версию
  - Где что живёт: статус (draft/agreed, CHECK), identity (Unicode(64) NOT
    NULL, сервер генерит при отсутствии), комментарий (Unicode(500) NULL),
    операнды (client_ref Unicode(64) UNIQUE, capture_id FK NOT NULL,
    basis_batch_id FK NULL — ГФП), created_by, created_at (DATETIME2 +
    SYSDATETIME() на MS SQL — канон 0002/0013) — plan_version; версионный
    набор входов (version_id × declared_batch_id, PK составной) —
    plan_version_input; снимок сверки (PK version_id+period+
    analytic_group_code, FK на dict_analytic_group, CHECK disposition_status)
    — plan_balance_snapshot
  - Идемпотентный ключ записи — client_ref UNIQUE, симметрично
    declared_input_batch; страховка гонки — UNIQUE в СУБД (IntegrityError →
    409, не тихая замена)
  - downgrade отказывает ДО любых DDL при живых версиях (история записей
    экрана; DROP при живых данных — тихая потеря, канон 0011/0013); пустые
    таблицы откатываются чисто; грабля 10635 (ONLINE=ON после UPDATE при
    LOB) не применима — только CREATE
  - Канон витрины (PQ-маппинг каналов, виды фактов, шкалы мер) вынесен в
    vitrine.py — ОДИН источник правды для чтения (planning_screen) и записи
    (screen_version); дубль канона запрещён докстрингом
  - Экранная свёртка против файлового INV-2: mass_g допускает отрицательные
    итоги (ЕщеЗаяв перезаказа честно < 0); нижняя граница файлового инварианта
    на экранный путь НЕ распространяется, верхняя (ширина DECIMAL) —
    проверяется
ОТСТУПЛЕНИЯ ОТ БРИФА: нет — все развилки, оставленные брифом за реализацией
  (новая таблица против расширения load_batch; состав колонок снимка сверки;
  идемпотентный ключ), решены в границах REQ и зафиксированы выше
НЕ СДЕЛАНО (осознанно, вне этого окна):
  - миграция 0016 на копии БД и деплой — человек (runbooks; валидация DDL
    под mssql.dialect() — тестом)
  - живой прогон контура: серверные интеграционные тесты — in-memory SQLite,
    не MS SQL (грабля «SQLite не воспроизводит MS SQL»); живая запись версии
    из экрана — после деплоя, контурный лимит plan-output ≤ 3 версии, вести
    2–3 записями
ОТЛОЖЕНО: пусто (гейты ещё не гонялись, находок сверх мандата в реализации нет)
ОТКРЫТО: гейты verify+review по этой заморозке не запускались — их запускает
  планирующее окно; вердикты docs/gates/027-{verify,review}.md ожидаются;
  вопросов владельцу из реализации не возникло
ДАЛЬШЕ: гейты verify + review одним SHA продуктового кода (462fac9, инкремент
  7109738..462fac9; предмет — [Δ]: запись в БД + миграция + расчётный итог →
  оба гейта, маршрут GLM-5.3 · medium); при PASS — MR открывает оператор;
  следующее окно — Э2-3 (UI-пачка: селекты слепка/базиса, «Согласовать» в
  интерфейсе, подсветка, выставка) по пп. 33–36 чек-листа 023
ГРАБЛИ:
  - r2 = floor(x+0.5), НЕ half-away-from-zero: на отрицательных полушах
    расходится с Math.round-портом; ЕщеЗаяв перезаказа отрицателен честно
  - экранная и файловая версии в ОДНОМ регистре plan_output_fact/load_batch:
    пиннинг ретенции не различает источник — при будущих правилах чистки
    версий учитывать
  - fresh-проверки операндов — переиспользованы из declared-inputs: ловят
    устаревший слепок/базис ДО записи, 409 несёт fresh_operands
  - downgrade 0016 при живых версиях — RuntimeError, не тихий DROP: откат
    живой истории — явное решение владельца
```

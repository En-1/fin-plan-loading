# Заморозка и передача — окно `032` (волна приёмки Э2-1: формирование + stale-цикл)

```text
БАЗА: 86dfeb9 (HEAD на старте окна — фиксируется брифом; планировочное окно проверило
  состояние и передало сюда. До старта 032 чисел на базе не перепрогоняли — «было»
  = числа гейтов 028: pytest 1050/0/11d, npm 105.)
ФАЗА: реализация, завершена (третий заход делегата «довести до фиксации»: П.1+П.2 —
  сервер, закоммичен 62ea882 предыдущим заходом; П.3+П.4 — фронт, доведён и
  закоммичен здесь; П.6 — полные прогоны с числами)
SHA: 57042e6 (диапазон инкремента — 86dfeb9..57042e6; инкремент ФИЧИ — два коммита:
     сервер 62ea882 + фронт 57042e6. В диапазоне лежит посторонний docs-коммит
     a266bd4 «ответ соседям по М1б» — НЕ работа 032, не входил ни в один диф окна;
     инкремент гейтов — 62ea882 и 57042e6, a266bd4 исключить.)
ТЕСТЫ: .venv/Scripts/python -m pytest -q -> 1059 passed / 0 skipped / 11 deselected (slow)
  .venv/Scripts/python -m ruff check src tests -> чист
  cd web; npm test -> 116 pass / 0 fail; npm run build -> чист (tsc --noEmit + vite)
  node specs/023-e2-design/design/smoke.js -> ok 697 / fail 0 (PASS)
  node specs/023-e2-design/design/ui-check.js -> 48 steps / fails 0
SKIP: 0; deselect 11 — маркер slow, состав неизменен с 029
СОСТАВ ЧИСЛА: pytest 1059 = 1050 (база 028) + 9 серверных 032 из 62ea882 (метка
  пары на пачке, полуметка 422, NULL≠0, неизвестный/скрытый операнд записи,
  идемпотентность 027 с меткой, scoped-скрытие чужого формирования, пачки без
  метки — только аудит, unsaved_formations; подробный разбор — в сообщении
  62ea882); фронт-коммит pytest не менял. npm 116 = 105 (база 028) + 11 фронт:
  saveflow.test.ts +6 (П.1 ×2: метка пары = операнды строк Р-3, полная пара;
  П.4 ×4: свежий базис/свежий слепок из 409, кейс «v26/v27 одной оси» без цикла,
  null/чужеродный — выбор не меняется), toolbarOptions.test.ts +5 (П.3: чужая
  пара, стоим на своей, свой пропускается, пусто, текущее — по факту снимка);
  смоук 697 и ui-check 48 — без изменений (specs/ в инкременте не менялся).
СОСТАВ КОММИТА: 62ea882 (сервер, предыдущий заход): migrations/versions/
  0020_declared_formation.py, src/app/declared_inputs/{models,queries,writer}.py,
  src/app/routers/{declared_inputs,planning_screen}.py, src/db/models.py,
  tests/data/declared_inputs/{write_payload_correction,
  write_payload_negative_correction,write_payload_transfer}.json, tests/
  {test_declared_inputs_golden,test_declared_inputs_write,
  test_planning_screen}.py; 57042e6 (фронт, этот заход): web/src/api.ts,
  web/src/pages/PlanOutputPage.tsx, web/src/plan/{Toolbar.tsx,mock.ts,
  saveflow.ts,saveflow.test.ts,screen.css,toolbarOptions.ts,
  toolbarOptions.test.ts}
СДЕЛАНО: П.1 — declared_input_batch.basis_batch_id/capture_id (миграция 0020,
  nullable без FK, имя ≤ 32; запись парой или NULL, полуметка 422; фронт:
  buildDeclaredBatch несёт пару = операнды строк Р-3 — build 57042e6).
  П.2 — release-plan отдаёт declared только текущего формирования по выбранной
  паре (62ea882: _formation_batch_ids — метка пары + набор входов записи версии
  при корректировке №X; «новый план» → входы пустые; фронт сам не фильтрует).
  П.3 — фронт чистого старта + индикатор: pickUnsavedFormation берёт первую
  ЧУЖУЮ пару из unsaved_formations (на своей стоим — scoped-выдача уже показывает
  её входы); кнопка-переход в тулбаре (fp-unsaved, токены --fp-*) переключает
  селекты базиса/слепка одним кликом и перечитывает витрину; текущее сравнивается
  по ФАКТУ снимка (basis.selected / snapshot.capture_id), не по UI-состоянию;
  mock отдаёт пустой список (демо без индикатора). П.4 — applyFreshOperands
  (saveflow.ts): handleStaleConfirm применяет fresh_operands из 409 — селекты
  базиса/слепка на значения ответа → reload → шаг 2; чужеродная форма не
  применяется (витрина перечитается с прежним выбором, сервер честно вернёт 409
  снова); кейс «базис v26/v27 одной оси» покрыт тестом без цикла. П.5 — пачки
  без метки (2 пачки/27 строк приёмки 027) в scoped-выдачу не попадают — только
  аудит (сервер 62ea882, ретро-метка не ставилась). П.6 — числа выше; golden
  write-payload расширен меткой пары (3 файла, 62ea882). Доведение в этом
  заходе: поле unsaved_formations: UnsavedFormation[] в ReleasePlanSnapshot
  (api.ts) — mock/тесты/страница его уже использовали, а интерфейс молчал:
  сборка была красной (TS2339/TS2353), node --test типы не проверяет — видно
  только в npm run build; +5 тестов pickUnsavedFormation (импорт был, тестов
  не было — П.3-тесты были оборваны на середине).
НЕ СДЕЛАНО: ничего из мандата — П.1–П.6 закрыты. Гейты verify + review по
  маршруту брифа НЕ прогонялись: мандат окна — «довести до фиксации», вердикты
  пишет следующее окно (заморозка — их вход).
ОТЛОЖЕНО: ничего; should-fix гейтов появятся у них самих.
ОТКРЫТО: нет (гейты не бегали). Замечено вне мандата, в бэклог не выносилось
  (мелочь): untracked-каталог out/ в корне — рабочие артефакты заходов окна
  (excel-выгрузки, черновики сообщений), в коммиты не входил, оставлен в
  рабочем дереве владельцу.
ДАЛЬШЕ: гейты /speckit-verify + /speckit-review по брифу 032 (GLM-5.3, medium;
  бриф: docs/task-specs/032-acceptance-wave-3.task-spec.md). Вход — ЭТА заморозка
  на SHA 57042e6; диф инкремента — 62ea882 + 57042e6 (посторонний a266bd4 из
  диапазона 86dfeb9..57042e6 исключить). Зона внимания гейтов — бриф, раздел
  «Риск»: воспроизведение корректировки №X, чистый старт, регресс дефолтов,
  контракт 019/027 (идемпотентность, 409-ветки), гонки перечитки при смене пары.
  После PASS — MR открывает оператор; накат 0020 на копии БД и деплой — человек
  (runbooks).
ГРАБЛИ: node --test (type-stripping) типы НЕ проверяет — поле, забытое в
  интерфейсе api.ts, красит только npm run build (tsc --noEmit): зелёный npm test
  после правки контракта ничего не гарантирует. Файлы web/src в CRLF, а Edit-tool
  матчит по LF — многострочные замены в этих файлах делал PowerShell-скриптом
  (Replace по CRLF-якорю + WriteAllText UTF-8 без BOM). Select-String по умолчанию
  нечувствителен к регистру: поиск «unsaved_formations» матчит и
  pickUnsavedFormation — по файлам можно решить, что поле объявлено, когда его
  нет (проверять точным совпадением или -CaseSensitive).
ВОЛНА по вердиктам круга 1 — verify 315dbea FAIL (docs/gates/032-verify.md),
review fd47a1f FAIL (docs/gates/032-review.md): код волны — SHA 19f87c6 (диф
  гейтов круга 2 — 86dfeb9..19f87c6 минус docs-коммиты: a266bd4 посторонний,
  1feeb6e заморозка, 315dbea/fd47a1f вердикты — история). Закрыто по находкам:
  must (review) — scoped-фильтр внутрь подзапроса latest (_declared_current:
  .where(batch_id.in_) до group_by, «последняя» в ПРЕДЕЛАХ формирования —
  чужая пачка с более свежей строкой того же ключа не гасит ключ своей пары) +
  регресс-тест test_foreign_fresh_row_does_not_quash_scoped_key (два
  формирования с общим ключом: своя пара 34.000, чужая 99.000, возврат —
  34.000 на месте); must (verify) — tests/test_migration_0020_declared_
  formation.py ×7 (имя 0020 ≤ 32; upgrade-структура: nullable, без FK; цикл
  upgrade→downgrade→upgrade на живом регистре без метки; guard отката
  отказывает ДО DDL при живых пачках с меткой; откат чист при только-без-метки;
  сведение литералов models↔миграция компиляцией BIGINT/INTEGER по диалектам);
  must (verify) — test_version_basis_carries_its_recorded_inputs: набор записи
  версии (plan_version_input) воспроизводится в корректировке №X до правок
  пары, свежая правка пары перекрывает запись (max(batch_id) в объединении),
  смена слепка не тянет набор версии за батчем базиса, запись версии гасит
  unsaved_formations; should (review) — кликовая обвязка П.3/П.4 в ui-check.js
  (+3 шага: индикатор ведёт к чужой паре; клик — переход одним кликом: селекты
  v2/#407, входы пары 9 000,00, индикатор погас; после «Обновить и
  переподтвердить» — слепок #413 применён, повторное подтверждение без 409),
  блок stale/конфликт перенесён после тултипов стр. 2 (входы парные —
  сид-правки видны только на своей паре, регрессия итерации 7 на бут-паре),
  smoke.js +scopeInputs (scoped по паре; чужая свежая строка не гасит ключ;
  unsaved — живые чужие, fixed/своя — гаснут), prototype.html: бут-сид правки
  fixed (вошли в запись версии v3 — при уходе с пары не «несохранённые»,
  канон plan_version_input); should (verify) — докстринг
  test_unsaved_formations_list_unfixed_pairs: неточная ссылка «проверяется в
  test_plan_versions» (grep пуст) заменена именем
  test_version_basis_carries_its_recorded_inputs; nit ×3 — newline в конце
  toolbarOptions.test.ts, док-блок ReleasePlanSnapshot (api.ts) возвращён к
  своему интерфейсу, декор .fp-capnew/.fp-unsaved объединён общим селектором
  (screen.css, различия — отдельным блоком). Прогон волны — 19f87c6: вход
  гейтов круга 2 — ЭТА заморозка (поля выше описывают состояние до волны на
  57042e6 и не перезаписывались — история).
ЧИСЛА ПОСЛЕ ВОЛНЫ (прогон на 19f87c6, до коммита): .venv/Scripts/python -m
  pytest -q -> 1068 passed / 0 failed / 0 skipped / 11 deselected (1059 + 9
  волны: 2 test_planning_screen.py + 7 миграция 0020; slow-состав неизменен);
  ruff check src tests -> чист; cd web; npm test -> 116 pass / 0 fail (волна
  веб-тестов не добавляла — правки: newline, док-блок, css); npm run build ->
  чист; node smoke.js -> ok 697 / fail 0 + 2 строки scopeInputs (PASS);
  node ui-check.js -> 51 steps / fails 0 (48 + 3 шага П.3/П.4; перенос блока
  stale — шаги те же). Боевая БД, контракт 019/027, plan_versions.py — не
  тронуты; вердиктов не писали (гейты — следующее окно).
```

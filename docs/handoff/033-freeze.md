# Заморозка и передача — окно `033` (отчётная пачка Э2-3 + UX-хвост приёмки 035/036)

```text
БАЗА: 13fbb78 (HEAD на старте окна — бриф + роадмап Э2-3, первый коммит окна;
  исполнение волной делегатов: 0a42ae1 — П.1+П.4, 38beee4 — П.2-сервер,
  e410f83 — П.2+П.5-фронт, 1024a26 — П.3, c4ab72f — П.6, ca8c056 — П.7;
  этот заход — узкий мандат «довести до фиксации»: полный прогон и заморозка,
  код не менялся. Гейты круга 1 — docs-only на ca8c056: verify PASS bafbebf,
  review FAIL 5a81579 (docs/gates/033-review.md).
  ВОЛНА ПРАВОК после review к.1 — этим заходом: бриф дополнён ДО кода (внутри
  a3f95ff), код+тесты ОДНИМ код-коммитом a3f95ff, заморозка+бэклог — docs-коммитом
  следом. Гейты круга 2 — docs-only на 2511c60: verify PASS 72e536d, review FAIL
  546abe3 (docs/gates/033-review.md, круг 2 — актуальный).
  ВТОРАЯ ВОЛНА (Исправление 2 — последнее допустимое) после review к.2 — этим
  заходом: код+тесты+бриф(S1) ОДНИМ код-коммитом 62932d0, заморозка+бэклог(N1) —
  docs-коммитом следом.)
ФАЗА: реализация завершена (код шести коммитов выше; бриф-дополнения —
  dae1ec2 (REQ-7е) и дополнение REQ-6 в c4ab72f, оба ДО кода по правилу
  «бриф раньше кода»; прогон и заморозка — 1d78364) → гейты круга 1 (verify
  PASS bafbebf, review FAIL 5a81579) → волна правок после review к.1 (a3f95ff:
  must_fix + should_fix ×2 + nit + deferred в бэклог) → повторные гейты круга 2:
  verify PASS 72e536d (правка [Δ] — ответ release_plan и write-payload
  справочника), review FAIL 546abe3 (must_fix — двойное округление прогноза
  брака на фронте, экран ≠ запись на 0.01 г) → вторая волна правок (62932d0:
  must_fix M1 + S1 в код-коммите, N1 — строка в docs/backlog.md) → повторные
  гейты круг 3 (последний по пределу трёх прогонов).
SHA: 62932d0 (последний КОД-коммит фичи — вторая волна, review к.2: a3f95ff
     (код+тесты) + 2511c60 (тест-фикстуры web) + 62932d0 (округление прогноза
     брака: formulas.ts, тесты обоих портов, фикстура 033, бриф S1); диапазон
     инкремента — 13fbb78..62932d0 — ДЕСЯТЬ код/бриф-коммитов: 0a42ae1, 38beee4,
     e410f83, dae1ec2 (docs-only: бриф), 1024a26, c4ab72f, ca8c056, a3f95ff,
     2511c60, 62932d0; между ca8c056 и a3f95ff — три docs-only (1d78364 заморозка,
     bafbebf verify, 5a81579 review), между a3f95ff и 2511c60 — docs-only
     15eaf68 (заморозка), между 2511c60 и 62932d0 — три docs-only (387891b
     заморозка, 72e536d verify, 546abe3 review), посторонних коммитов в
     диапазоне нет. Прогоны ниже — на рабочем дереве = 62932d0.)
ТЕСТЫ (вторая волна, дерево = 62932d0, Linux):
  .venv/bin/python -m pytest -q -> 1115 passed / 0 failed / 0 skipped /
  11 deselected (1241.60s = 20:41; полный прогон этим заходом, PID 40806,
  лог _scratch/gates/f2_pytest-full.log; два ранних запуска убиты таймаутом
  клетки вместе с ядром — числа не давали)
  .venv/bin/python -m ruff check src tests -> All checks passed! (на 62932d0)
  точечный pytest tests/test_planning_formulas_033.py -> 3 passed (на 62932d0)
  cd web; npm test -> 154 pass / 0 fail (на 62932d0, прогнал оркестратор после возврата
  делегата; в среде делегата npm заблокирован согласием) = 153 + 1
  cd web; npm run build -> чист (tsc --noEmit + vite build, 20.78s; на 62932d0)
  Хуки --gate оркестратора: task-spec-complete (бриф 033) — rc=0, вывод 0 байт
  (литерал убран волной); process-set-budget — rc=0, 0 байт.
  Точечные прогоны делегата (node --test, ДО/после правки):
  rollupParity33.test.ts 6/6 (ДО правки formulas.ts — КРАСНЫЙ: 6 tests / 3 fail,
  actual 0.13 / expected 0.12 — _scratch/gates/f2_red.log), model.test.ts 9/9,
  exportExcel.test.ts 19/19, formulas.test.ts 22/22.
  node specs/023-e2-design/design/smoke.js -> 697 / 0 и ui-check 63 / 0 — БЕЗ
  ИЗМЕНЕНИЙ, код прототипа не тронут (не перегонялись; числа круга 2).
  Прогоны круга 2 (волна review к.1, дерево = 2511c60): pytest 1114/0/0/11
  (1275.19s = 21:15), ruff чист, npm test 153/0, npm run build чист (21.95s).
  Прогоны круга 1 (на ca8c056 — код a3f95ff минус волна): pytest 1106, npm 151,
  build чист — docs/gates/033-verify.md; смоук/ui-check тут совпали с ними.
SKIP: 0; deselect 11 — маркер slow, состав неизменен с 029 (живая БД не поднимается).
СОСТАВ ЧИСЛА (вторая волна, прирост к 1114): pytest 1115 = 1114 + 1, 0 удалено:
  test_planning_formulas_033.py +1 — test_working_brak_forecast_rounding_parity
  (:161 — ЭТАЛОН сервера для фронта: 1.249 × 0.1 → 0.12, 12.349 × 0.1 → 1.23,
  200 × 0.15 → 30, 30 × 0.1 → 3, 100 × 0.1235 → 12.35, 1000.001 × 0.03 → 30;
  зелёный и ДО, и после правки фронта — серверный код не менялся);
  ДОПОЛНЕНА НА МЕСТЕ (счёт не меняет): test_server_rollup_033_fixture — общая
  фикстура 033 с парами «ТестОкр1»/«ТестОкр2» (dir_calc: 1.249 → прогноз 0.12,
  12.349 → 1.23; release 1.13/11.12; release_orders 0.00/0.00); существующие
  ожидания не менялись — пары только в dir_groups: группы, строки, балансы и
  «Расч. выпуск» прочих направлений не затронуты, порядок dir_calc сохранён
  (новые направления сортируются после «Розницы»).
  npm: rollupParity33.test.ts +1 (:149 — workingBrak, 6 пар; ДО правки красный)
  → npm 154 = 153 + 1; тесты computeAll dirCalc и releaseOutput — те же,
  теперь читают расширенную фикстуру (счёт не меняют).
СОСТАВ ЧИСЛА (волна правок review к.1, прирост к 1106): pytest 1114 = 1106 + 8, 0 удалено:
  test_dictionaries.py +5 — REQ-3 (test_scrap_rate_invalid_value_returns_422,
  параметризация «abc»/−0.1/1.5/5 → 422: не-число и выход за 0..1 на проводе;
  test_scrap_rate_bounds_accepted_and_bad_update_keeps_row: границы 0/1
  включительные, строка «0.05» с формы принята, неверный PUT → 422 и строка цела);
  test_plan_versions.py +3 — REQ-2 (блок basis_repro в ОТВЕТЕ release_plan:
  A — файловый базис 100 без заголовка версии → ВЭД 260/200, Розница 0/10;
  B — версия с declared-входами после согласования → ВЭД 245/185, до
  согласования дефолт — файловый 100 с числами A; C — строки слепка скрыты
  очисткой → блок null, снимок жив 200);
  ПЕРЕПИСАНЫ НА МЕСТЕ, счёт не меняют: test_plan_versions.py —
  test_scrap_rate_feeds_working_brak_and_absence_is_zero (+сверка scrap_rates
  на проводе: {} без записи; с записью — строка Decimal = 0.15).
  npm 153 = 151 + 2: model.test.ts +1 — scrap_rates
  снимка → scrapRates расчёта (buildScreenModel + computeAll: brak 30 =
  max(20; 200 × 0.15), brakForecast 30 ≠ 0, zmb 170; без ставки 20/0/180),
  фикстура snap() получила scrap_rates; drafts.test.ts +1 — parseNum
  U+2212/U+2013 как минус; ПЕРЕПИСАНЫ НА МЕСТЕ: drafts.test.ts — тест parseNum
  (U+2212 прежде null → −12000.5).
  Состав круга 1 (без изменений):
СОСТАВ ЧИСЛА КРУГА 1: pytest 1106 = 1083 (база 036) + 23 новых, 0 удалено:
  test_planning_formulas_033.py (НОВЫЙ, П.1+П.4) +2 — test_working_brak_
  three_branches (REQ-4: закрытый = факт / месяц as_of = max(факт,
  фактЗапуск × %) / будущий = 0 / ставки нет = 0% / слепка нет — факт) и
  test_server_rollup_033_fixture (сервер-порт общей golden-фикстуры 033:
  группы с рабочим браком и тултипом, dirCalc направленческий разрез,
  release_output «Расч. выпуск», release_orders Δзаказов, балансы,
  минус-перенос в tr);
  test_migration_0022_dict_scrap_rate.py (НОВЫЙ, П.3) +9 — REQ-3 (следование
  0021, длина revision_id, колонки, уникальность кода, цикл, отказ
  downgrade при строках, успех на пустой, компиляция mssql, литералы
  моделей);
  test_migration_0023_declared_transfer_sign.py (НОВЫЙ, П.6) +9 — REQ-6
  (минус принимается, 0 отвергается, 0-корректировка + положительный
  перенос, замена констрейнта ПО ИМЕНИ, цикл, отказ отката ДО DDL при живых
  минус-переносах, возврат литерала 0018 дословно, компиляция mssql,
  литерал = головная ревизия 0023);
  test_dictionaries.py +2 — REQ-3 (CRUD-roundtrip справочника «% брака»,
  422 без обязательного поля);
  test_plan_versions.py +1 — REQ-3+REQ-4 (test_scrap_rate_feeds_working_
  brak_and_absence_is_zero: ставка входит в операнды load_operands,
  отсутствие записи = 0%);
  ПЕРЕПИСАНЫ НА МЕСТЕ, счёт не меняют: test_declared_inputs_write.py —
  test_negative_transfer_rejected → test_negative_transfer_accepted (минус
  у переноса → 200, знаковая масса в чтении/аудите), test_migration_0018_
  declared_mass_sign.py — голова инварианта 0018 → 0023, литералы.
  npm 151 = 139 (база 036) + 12 новых: rollupParity33.test.ts (НОВЫЙ, П.1)
  +5 — workingBrak три ветви, computeAll группы, computeAll dirCalc,
  releaseOutput («Расч. выпуск» за пересечение, БЕЗ переносов),
  releaseOrders (ΣПН за пересечение) — та же фикстура tests/golden/
  screen_rollup_033_fixture.json (одна свёртка — два порта, сервер/фронт);
  formulas.test.ts +2 — минус-перенос (тождество обратной пары X+1 → X, ПВ
  в обе стороны, comp) и pvChange («Изм ПВ»: пересечение / bp нет = 0 /
  без пересечения = null / отрицательная дельта — честное число);
  exportExcel.test.ts +4 — REQ-7е («Расч. выпуск»/«Δвып»/«Δзак» с числами
  дельт и форматом, без basis_repro Δ не заполняются, «Изм ПВ» по
  группам + Итого, без базиса не заполняется);
  saveflow.test.ts +1 — минус-перенос: знаковая масса в payload
  («-12000.000»), сборка не блокирует;
  ПЕРЕПИСАНЫ НА МЕСТЕ, счёт не меняют: exportExcel 6 (сдвиг колонок +3,
  срез 15.12, basis_repro в фикстуре), saveflow 2 (итог 0 запрещён,
  «итог-абсолют» → знаковая масса), toolbarOptions 2 (точка статуса У ПОЛЯ,
  метки «vNN» без ⬤ — REQ-7б), drafts 1 (комментарии).
  смоук 697 и ui-check 63 — БЕЗ прироста (= база 036): prototype.html /
  smoke.js / ui-check.js инкрементом не тронуты (см. ОТСТУПЛЕНИЯ, п.3).
СОСТАВ КОММИТА (вторая волна): 62932d0 — web/src/plan/{formulas.ts (workingBrak:
  целочисленный прогноз без r2 + докстринг, почему), rollupParity33.test.ts},
  tests/golden/screen_rollup_033_fixture.json, tests/test_planning_formulas_033.py,
  docs/task-specs/033-report-pack-ux-wave.task-spec.md (S1 — без литерала) —
  5 файлов, +166/−4; docs-коммит следом — эта заморозка + docs/backlog.md (N1).
СОСТАВ КОММИТА (волна правок review к.1): a3f95ff — docs/task-specs/033-report-pack-ux-wave.
  task-spec.md (дополнение ДО кода), src/app/routers/{planning_screen.py,
  dictionaries.py}, src/app/dictionaries_meta.py, tests/{test_dictionaries.py,
  test_plan_versions.py}, web/src/api.ts, web/src/plan/{model.ts, mock.ts,
  drafts.ts, model.test.ts, drafts.test.ts} — 12 файлов, +297/−9; 2511c60 —
  web/src/plan/{exportExcel.test.ts, model.test.ts} (+4/−2: фикстура под
  scrap_rates, имя направления в тесте); docs-коммит
  следом — эта заморозка + docs/backlog.md (D1).
СОСТАВ КОММИТА КРУГА 1: 0a42ae1 (П.1+П.4): src/app/planning/{formulas.py,
  screen_version.py}, tests/golden/screen_rollup_033_fixture.json (НОВАЯ),
  tests/{test_planning_formulas_033.py (НОВЫЙ), test_plan_versions.py},
  web/src/plan/{formulas.ts, model.ts, OrdersTable.tsx, OutputTable.tsx,
  exportExcel.ts, exportExcel.test.ts, rollupParity33.test.ts (НОВЫЙ)};
  38beee4 (П.2-сервер): src/app/planning/{formulas.py, screen_version.py},
  src/app/routers/planning_screen.py, tests/golden/screen_rollup_033_
  fixture.json, tests/test_planning_formulas_033.py;
  e410f83 (П.2+П.5-фронт): web/src/api.ts, web/src/plan/{OrdersTable.tsx,
  OutputTable.tsx, formulas.ts, formulas.test.ts, mock.ts,
  rollupParity33.test.ts};
  dae1ec2 (docs-only): docs/task-specs/033-report-pack-ux-wave.task-spec.md;
  1024a26 (П.3): migrations/versions/0022_dict_scrap_rate.py (НОВАЯ),
  src/app/{dictionaries_meta.py, planning/screen_version.py},
  src/db/models.py, tests/{test_dictionaries.py, test_migration_0022_dict_
  scrap_rate.py (НОВЫЙ), test_plan_versions.py};
  c4ab72f (П.6): migrations/versions/0023_declared_transfer_sign.py (НОВАЯ),
  docs/task-specs/033-report-pack-ux-wave.task-spec.md (дополнение REQ-6),
  specs/023-e2-design/functional-design.md (Р-5: перенос — знаковая
  величина), src/app/{declared_inputs/models.py, planning/formulas.py,
  routers/declared_inputs.py}, src/db/models.py, tests/golden/screen_
  rollup_033_fixture.json, tests/{test_declared_inputs_write.py,
  test_migration_0018_declared_mass_sign.py, test_migration_0023_declared_
  transfer_sign.py (НОВЫЙ)}, web/src/pages/PlanOutputPage.tsx,
  web/src/plan/{InputCells.tsx, OutputTable.tsx, dialogs.tsx, drafts.ts,
  drafts.test.ts, exportExcel.ts, formulas.ts, formulas.test.ts,
  saveflow.ts, saveflow.test.ts};
  ca8c056 (П.7): web/src/pages/PlanOutputPage.tsx, web/src/plan/{Balance_
  Panel.tsx, CmpTable.tsx, OutputTable.tsx, SaveDialogs.tsx, Toolbar.tsx,
  exportExcel.ts, exportExcel.test.ts, toolbarOptions.ts,
  toolbarOptions.test.ts}.
СДЕЛАНО: П.1 (REQ-1, 0a42ae1) — «Расчётный выпуск» за пересечение =
  (ΣЗапуск − ΣБрак_раб) + Остатки + ΣЕщеЗаяв, БЕЗ переносов, одной колонкой
  в таблице направлений (строка-заголовок направления, OrdersTable);
  направленческий разрез операндов dir_groups (пары направление × группа) в
  compute_rollup И computeAll — паритет на общей фикстуре 033.
  П.2 (REQ-2, 38beee4 + e410f83) — сервер: basis_repro_sums
  (screen_version.py:740) — второй расчёт снимка от операндов БАЗИСНОЙ
  версии (PlanVersion.capture_id + PlanVersionInput; файловый базис — слепок
  батча без declared-входов, «план прошлый» — его собственные строки;
  check_fresh=False, сентинел client_ref «basis-repro» — только чтение),
  итоги pv/pn по направлениям за пересечение → блок basis_repro в ответе
  release_plan рядом с basis_plan (planning_screen.py:888-907; отказ
  операндов → лог, блок None — деградация, не 422); фронт: колонки «Δвып»/
  «Δзак» в строке направления (паттерн izd: цвет по знаку, без блока —
  пусто), CODE_TO_VITRINE — код справочника → имя витрины.
  П.3 (REQ-3, 1024a26) — модель dict_scrap_rate (analytic_group_code FK на
  dict_analytic_group, rate Numeric(6,4) — ДОЛЯ: 0.05 = 5%, уникальность по
  коду), миграция 0022 (сид ПУСТ — редактирование владельцем через экран;
  паттерн 0019: guard отката ДО DDL, FK-защита вырождается в защиту ДАННЫХ —
  обратных ссылок на таблицу нет), запись в DICTIONARIES
  (dictionaries_meta.py — экран справочников строится по /meta, фронт не
  тронут), чтение в load_operands рядом с AnalyticGroup-select → scrap_rates
  операндов; отсутствие записи = 0% (NULL-политика). Питает REQ-4 и
  воспроизведение REQ-2.
  П.4 (REQ-4, 0a42ae1) — brak(X) рабочее значение: месяц < месяца as_of
  слепка → факт; месяц = as_of → max(факт, фактЗапуск × %АГ); месяц > as_of
  → 0; клетка брака — рабочее значение с тултипом «факт X · прогноз Y»;
  ПВ (zmb = zap − brak), балансы, свёртка записи — по рабочему значению;
  golden-фикстура 033 — новая (старые версии при воспроизведении
  пересчитываются по новой формуле — осознанное, решение владельца 14.12).
  П.5 (REQ-5, e410f83) — «Изм ПВ» в «Выпуске по группам»: Σ(ПВ_тек −
  «Итого»-строки базиса) за пересечение (pvChange; bp — базисные «Итого»,
  model.ts), без базиса — пусто (как «Изм от»).
  П.6 (REQ-6, c4ab72f) — перенос со знаком: сервер parse_declared_body —
  минус допускается, ровно 0 запрещён (200 с знаковой массой); миграция 0023
  меняет CHECK 0018 на (period = request_period) OR (mass_g <> 0), имя
  ck_declared_input_row_mass_signed (паттерн 0018: dialect-ветвление, WITH
  CHECK ADD, guard отката ДО DDL на живых минус-переносах, откат возвращает
  литерал 0018 дословно); литерал db/models.py синхронен, головная ревизия
  инварианта 0018 → 0023 (тест 0018 — исторический); фронт:
  buildTransferDraft / saveflow / инлайн-ввод / редактор — 0 отбрасывается,
  минус жив, клетки переноса показываются со знаком (signedG); ФД Р-5:
  перенос — знаковая величина, направление = знак.
  П.7 (REQ-7, ca8c056) — (а) дропдауны «Базис/Версия/Слепок» — width
  max-content (умолчание «target» обрезало пункт); (б) точка статуса —
  зелёная/серая У ПОЛЯ селекта (.fp-dot-s + тултип-слово), из строки метки
  убрана (в инпуте была чёрной); (в) «Шаблон» = IconFileText, «Сохранить» =
  IconDeviceFloppy (прежде 📄/текст); (г) «Согласовать» — confirm-модал
  (текст брифа), «Отменить» — reset-модал (все пути подтверждены);
  (д) тултипы сокращены до одной фразы о смысле (Toolbar, CmpTable,
  OutputTable, BalancePanel, PlanOutputPage, SaveDialogs); (е) экспорт
  Excel: «Расч. выпуск»/«Δвып»/«Δзак» (лист «Заказы», итог направления за
  пересечение, rv = releaseOutput, Δ от basis_repro) и «Изм ПВ» (лист
  «Выпуск», pvChange); без базиса/воспроизведения — клетки не заполняются.
  П.8 (1d78364) — полный прогон круга 1 (числа выше), заморозка.
  Волна правок после review круга 1 (a3f95ff; вердикт docs/gates/033-review.md;
  бриф дополнён ДО кода — docs/task-specs/033-report-pack-ux-wave.task-spec.md:167):
  M1 must_fix — ставки «% брака» доходят до фронта («экран = запись»):
  src/app/routers/planning_screen.py:113 (импорт ScrapRate), :954 (чтение
  справочника ЦЕЛИКОМ — тот же источник, что load_operands), :996 (поле
  «scrap_rates» ответа release_plan: код группы → строка Decimal);
  web/src/api.ts:593 (тип ReleasePlanSnapshot.scrap_rates);
  web/src/plan/model.ts:331 (scrapRates из снимка — прежде жёстко {});
  web/src/plan/mock.ts:401 (scrap_rates: {}); тест
  web/src/plan/model.test.ts:265 (buildScreenModel + computeAll со ставкой:
  brak = max(факт 20; 200 × 0.15) = 30, brakForecast 30 ≠ 0, zmb 170; без
  ставки — 20/0/180); серверная сверка поля на проводе —
  tests/test_plan_versions.py:487 ({} без записи) и :506 (строка = 0.15).
  Гард роутера не тронут.
  S1 should_fix — валидация поля number справочников:
  src/app/routers/dictionaries.py:38 (_clean_number: Decimal(str(value)),
  не-число/NaN/∞ → 422, границы → 422) и :108 (ветка number в _clean_payload —
  и создание, и правка); src/app/dictionaries_meta.py:34 (DictField.min_value/
  max_value) и :135-136 (rate — 0..1, help дополнен); тесты
  tests/test_dictionaries.py:205 (параметризация «abc»/−0.1/1.5/5 → 422),
  :218 (границы 0/1 включительные, неверный PUT → 422, строка цела).
  S2 should_fix — серверный тест блока basis_repro в ОТВЕТЕ release_plan
  (исходник — замер verify вне репо, адаптирован под фикстуры tests/conftest.py):
  tests/test_plan_versions.py:538 (A — файловый базис без заголовка версии:
  ВЭД 260/200, Розница 0/10), :549 (B — версия с declared-входами после
  согласования: 245/185; до согласования — числа A), :584 (C — строки слепка
  скрыты очисткой → блок null, снимок жив); ручной расчёт — :511-522.
  N1 nit — web/src/plan/drafts.ts:21-23 (parseNum: U+2212/U+2013 → минус);
  тест web/src/plan/drafts.test.ts:52 (плюс правка на месте :39).
  D1 deferred (F21, вне мандата) — docs/backlog.md, «С измеренным эффектом»:
  basis_repro_sums делает второй load_operands на каждый GET release_plan;
  замер latency release_plan с basis_repro.
  Волна правок после review круга 2 (62932d0; вердикт docs/gates/033-review.md,
  круг 2 — актуальный, FAIL на 2511c60; Исправление 2 — последнее допустимое):
  M1 must_fix — паритет округления прогноза брака «экран = запись»:
  web/src/plan/formulas.ts:311-314 (workingBrak: прогноз считается ЦЕЛОЧИСЛЕННО
  без r2 — Zi = round(zap·1e3), Ri = round(rate·1e4), floor((Zi·Ri + 50000)/1e5)/100
  = точное серверное floor(x·100 + 0.5)/100; прежний r2 — двойное округление через
  масштаб 1e-3 для аддитивных формул — в окне x.xx45…x.xx4999 давал 1.249 × 0.1 →
  0.13 против 0.12 сервера, ~5 % пар; zap = null → 0, как прежде; докстринг
  :291-301 — почему без r2; dir_calc идёт через ту же функцию). Тесты TDD:
  web/src/plan/rollupParity33.test.ts:149 (6 пар: 1.249×0.1→0.12, 12.349×0.1→1.23,
  200×0.15→30, 30×0.1→3, 100×0.1235→12.35, 1000.001×0.03→30; ДО правки КРАСНЫЙ —
  6 tests / 3 fail, actual 0.13 / expected 0.12, _scratch/gates/f2_red.log),
  tests/test_planning_formulas_033.py:161 (те же пары — эталон сервера, зелёный
  и до, и после), общая фикстура 033 tests/golden/screen_rollup_033_fixture.json
  :17-18 (scrap_rates 00003/00004 = 0.1000), :116-133 (пары «ТестОкр1» 1.249 /
  «ТестОкр2» 12.349 в dir_groups), :355-412 (dir_calc → прогноз 0.12 / 1.23),
  :427-434 (release 1.13 / 11.12), :449-456 (release_orders 0.00) — существующие
  ожидания не менялись (пары не участвуют в группах и балансах).
  S1 should_fix — docs/task-specs/033-report-pack-ux-wave.task-spec.md:170 —
  буквальный литерал из фигурных скобок заменён словами («было жёстко пустым
  словарём»), смысл тот же; проверка хука: task-spec-complete.mjs --gate → rc=0,
  вывод пуст (прежде «БРИФ НЕПОЛОН / Остатки несработавшей подстановки»).
  N1 nit — docs/backlog.md:51 («Косметика»): дубль «Итого» «Изм ПВ»
  (OutputTable.tsx:228-245 / exportExcel.ts:462-476, кандидат pvChangeTotal) —
  вынести в formulas.ts рядом с pvChange; код НЕ менялся.
НЕ СДЕЛАНО: повторные гейты после второй волны (verify → review круг 3 —
последний) НЕ прогонялись — их пишет следующий заход, эта заморозка — их вход.
npm test / npm run build делегатом НЕ запускались (в среде заблокированы
согласием; точечные node --test — в ТЕСТАХ) — прогнал оркестратор на 62932d0:
npm test 154/0, npm run build чист (числа выше). Nit review к.1 №3 (specs/019 литерал CHECK — исторические,
не править, упомянуть в MR) и nit review к.2 №2-№4 (min/max поля справочника в
/meta и на инпуте; проверка масштаба rate — 0.12345/1e-07 проходят 0..1;
наблюдение про tsconfig и *.test.ts) вне мандата второй волны — не делались и
в бэклог не переносились (мандат N1 — только pvChangeTotal; остаток — решение
оркестратора по правилу «одной пачкой»). MR открывает оператор. Строка роадмапа
Э2-3 (статус окна 033) не обновлялась — вне мандата (обновляет следующее окно
вместе с гейтами, по прецеденту 036).
ОТЛОЖЕНО: ничего из мандата; в брифе «не входит» и не делались: known-edge
  client_ref (months/ost_assign), should №2 review-035, should/nit
  review-036 — docs/backlog.md, следующее плановое окно правок.
ОТКРЫТО: (1) ЗАКРЫТО волной правок (a3f95ff): сквозной серверный тест блока
basis_repro в ОТВЕТЕ release_plan (базис с declared-входами → pv/pn) — три
сценария A/B/C, tests/test_plan_versions.py:538/:549/:584. (2) ui-check шаги
REQ-5/REQ-7 не добавлялись — см. ОТСТУПЛЕНИЯ, п.3. (3) ЗАКРЫТО (2511c60): npm
test 153/0, npm run build чист — на a3f95ff было 19 fail, обе причины в тестах
(фикстура exportExcel без scrap_rates; канал вместо имени направления).
(4) Живой взгляд владельца — тултип
брака в месяце as_of со ставкой в справочнике: must_fix закрыт юнит- (фронт)
и серверным тестом (поле на проводе), на живом экране не смотрелся.
(5) ЗАКРЫТО второй волной (62932d0): must_fix review к.2 — прогноз брака на
экране ≠ записи на 0.01 г в ~5 % пар (двойное округление r2); фикс + 6 пар
паритета в обоих портах + фикстура 033; на живом экране не смотрелся (как (4)).
Untracked out/ — рабочие артефакты (вывод прогонов 033), в коммиты не входит.
ДАЛЬШЕ: ПОВТОРНЫЙ verify круга 3 ([Δ] расчёт: округление прогноза брака
фронт = сервер; для verify обязателен замер «экран = запись» МИНИМУМ НА ДВУХ
ставках — круглая (0.15 × 200 = 30) и «неудобная» (0.1 × 1.249 → 0.12, окно
двойного округления — находка review к.2; на живом снимке со ставкой лучше, чем
подача ставок фикстуры в computeAll напрямую — находка review к.1); числа npm
154/0 и build чист уже внесены выше — сверить) → review круг 3 (предел — три прогона,
это ТРЕТИЙ, последний; при FAIL остаток — одной пачкой в docs/backlog.md).
Бриф: docs/task-specs/033-report-pack-ux-wave.task-spec.md (дополнение волны
к.1 — :167). Вход — ЭТА заморозка на 62932d0; диф инкремента — 13fbb78..62932d0
(десять код/бриф-коммитов + семь docs-only: 1d78364, bafbebf, 5a81579, 15eaf68,
387891b, 72e536d, 546abe3); гейтам второй волны достаточно диапазона
2511c60..62932d0 (5 файлов, +166/−4). МИГРАЦИИ 0022 (справочник % брака, сид
  пуст) + 0023 (знак переноса): накат на КОПИИ app_fin_plan_db и деплой —
  ЧЕЛОВЕК (SQLite ≠ MS SQL — миграционные тесты на диалекте mssql); MR
  открывает оператор. Зона внимания — бриф, раздел «Риск»: формулы/golden
  (рабочий брак в ПВ/балансах/свёртке, направленческий разрез, базисное
  воспроизведение, минус-перенос на сервере и в миграции), запретные зоны
  НЕ тронуты: fresh-семантика 036 (write-путь writer.py инкрементом не
  менялся), модель «эталон—цепочка—факт» (только новые dict_scrap_rate и
  синхронный литерал CHECK), идемпотентность client_ref (только НОВЫЙ
  сентинел чтения «basis-repro»), READ-scoped входов.
ОТСТУПЛЕНИЯ БРИФА (осознанные, по правилу): (1) миграция 0023 — бриф REQ-6
  её НЕ называл: CHECK 0018 (period = request_period) OR (mass_g > 0)
  отвергает минус на уровне СУБД (IntegrityError → 500); бриф дополнен ДО
  кода (правка в c4ab72f, +7 строк, «Дополнение реализации, разведка 17.12,
  „бриф неполон“»). (2) REQ-7е: бриф считал «Расч. выпуск» уже входящим в
  экспорт — НЕ входил (расхождение бриф↔код, находка исполнителя e410f83):
  пункт (е) внесён в бриф ДО кода (dae1ec2, принцип ФД «что видно — то
  выгружается»), колонка добавлена в ca8c056. (3) «Проверка» REQ-5/REQ-7
  называла «ui-check шаг(и)» — шаги в ui-check.js/smoke.js/prototype.html НЕ
  добавлялись: REQ-1..REQ-5 закрыты юнит-паритетом (rollupParity33 /
  formulas / exportExcel + серверная фикстура), REQ-7 — юнит-тестами
  (toolbarOptions / exportExcel); живой взгляд — при приёмке владельца;
  числа смоука/ui-check остались базовыми (697/63). (4) REQ-6: ФД Р-5
  «итог-абсолют» заменён знаковой величиной — ФД §5/§7 поправлен в c4ab72f
  (бриф предписывал уточнить). (5) REQ-3, мелочи: имя модели dict_scrap_rate
  (бриф допускал dict_plan_scrap_rate «по конвенции»); значение — ДОЛЯ
  (0.05 = 5%, не проценты) под Numeric(6,4); downgrade-защита 0022 — защита
  ДАННЫХ, а не FK (обратных ссылок на таблицу нет). (6) Волна правок (a3f95ff):
  бриф дополнён ДО кода — scrap_rates в ответе release_plan и границы min/max
  поля справочника в брифе не описывались (task-spec.md:167). Расхождений
  документ↔код сверх перечисленных не найдено: карта кода брифа описывала
  ВХОД окна (строки сместились после правок — не расхождение).
ГРАБЛИ: в среде делегата PYTHONPATH подкладывает site-packages чужого Python
  поверх .venv (ImportError pydantic_core при `-m pytest`) — запускать
  `env -u PYTHONPATH .venv/bin/python -m pytest`; полный pytest на этом хосте
  под нагрузкой — 21 мин при load ~7 на 4 ядрах.
  Запуск `npm test`/`npm run build` из среды делегата может требовать согласия
  и блокироваться — web-прогоны планировать на сторону, где есть terminal;
  точечный `node --test <файл>` из execute_code идёт без согласия — им держится
  TDD-красный/зелёный. Фоновый прогон: `bash -lc "… &"` держит пайп subprocess —
  клетка падает по таймауту 300с ВМЕСТЕ с задачей (один прогон потерян);
  запускать Popen(start_new_session=True) с выводом в файл.
  Полный pytest ~6 мин — вывод в файл и хвостить (Out-File + tail,
  иначе теряется с таймаутом команды). Справочник % брака — ДОЛЯ (0.05 =
  5%), не проценты: при живой приёмке проверять ввод (экран строится по
  /meta, свой фронт не писался). Смоук/ui-check — слой ПРОТОТИПА (023):
  033 в него не добавлялся, новые колонки и UX проверяются npm-тестами
  продукта; расширять прототип имеет смысл только если владелец захочет
  живую демонстрацию пачки Э2-3 до MR.
```

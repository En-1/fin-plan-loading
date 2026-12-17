# Заморозка и передача — окно `033` (отчётная пачка Э2-3 + UX-хвост приёмки 035/036)

```text
БАЗА: 13fbb78 (HEAD на старте окна — бриф + роадмап Э2-3, первый коммит окна;
  исполнение волной делегатов: 0a42ae1 — П.1+П.4, 38beee4 — П.2-сервер,
  e410f83 — П.2+П.5-фронт, 1024a26 — П.3, c4ab72f — П.6, ca8c056 — П.7;
  этот заход — узкий мандат «довести до фиксации»: полный прогон и заморозка,
  код не менялся.)
ФАЗА: реализация, завершена (код шести коммитов выше; бриф-дополнения —
  dae1ec2 (REQ-7е) и дополнение REQ-6 в c4ab72f, оба ДО кода по правилу
  «бриф раньше кода»; прогон и заморозка — этим коммитом.)
SHA: ca8c056 (последний КОД-коммит фичи; диапазон инкремента —
     13fbb78..ca8c056 — РОВНО семь коммитов: 0a42ae1, 38beee4, e410f83,
     dae1ec2 (docs-only: бриф), 1024a26, c4ab72f, ca8c056, посторонних
     коммитов в диапазоне нет; заморозка — восьмой коммит окна, docs-only,
     код не трогает. Все прогоны ниже — на ca8c056, дерево кода после него
     не менялось.)
ТЕСТЫ: .venv/Scripts/python -m pytest -q -> 1106 passed / 0 failed / 0 skipped /
  11 deselected (379.90s)
  .venv/Scripts/python -m ruff check src tests -> All checks passed!
  cd web; npm test -> 151 pass / 0 fail
  cd web; npm run build -> чист (tsc --noEmit + vite build, 23.99s)
  node specs/023-e2-design/design/smoke.js -> ok: 697 / fail: 0 — PASS
    (selfTest-блоки — состав 036 без изменений: слой данных прототипа
    инкрементом не тронут, шагов 033 не добавлялось — см. ОТСТУПЛЕНИЯ, п.3)
  node specs/023-e2-design/design/ui-check.js -> 63 steps / fails: 0
SKIP: 0; deselect 11 — маркер slow, состав неизменен с 029 (живая БД не поднимается).
СОСТАВ ЧИСЛА: pytest 1106 = 1083 (база 036) + 23 новых, 0 удалено:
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
СОСТАВ КОММИТА: 0a42ae1 (П.1+П.4): src/app/planning/{formulas.py,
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
  П.8 (этот коммит) — полный прогон (числа выше), заморозка.
НЕ СДЕЛАНО: гейты verify + review по маршруту брифа НЕ прогонялись — мандат
  этого захода «довести до фиксации» (как 036): вердикты пишет следующее
  окно, заморозка — их вход. MR открывает оператор. Строка роадмапа Э2-3
  (статус окна 033) не обновлялась — вне мандата (обновляет следующее окно
  вместе с гейтами, по прецеденту 036).
ОТЛОЖЕНО: ничего из мандата; в брифе «не входит» и не делались: known-edge
  client_ref (months/ost_assign), should №2 review-035, should/nit
  review-036 — docs/backlog.md, следующее плановое окно правок.
ОТКРЫТО: (1) сквозного серверного теста блока basis_repro в ОТВЕТЕ
  release_plan (базис с declared-входами → pv/pn) нет: серверный порт покрыт
  функциями release_output/release_orders на общей фикстуре, проводка
  роутера — degradation-веткой; зона внимания verify-гейта. (2) ui-check
  шаги REQ-5/REQ-7 не добавлялись — см. ОТСТУПЛЕНИЯ, п.3. Untracked out/ —
  рабочие артефакты (вывод прогонов 033), в коммиты не входит.
ДАЛЬШЕ: гейты /speckit-verify + /speckit-review по брифу 033 (GLM-5.3, high —
  числа/формулы/golden; бриф: docs/task-specs/033-report-pack-ux-wave.
  task-spec.md). Вход — ЭТА заморозка на ca8c056; диф инкремента —
  13fbb78..ca8c056 (семь коммитов). МИГРАЦИИ 0022 (справочник % брака, сид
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
  ДАННЫХ, а не FK (обратных ссылок на таблицу нет). Расхождений
  документ↔код сверх перечисленных не найдено: карта кода брифа описывала
  ВХОД окна (строки сместились после правок — не расхождение).
ГРАБЛИ: полный pytest ~6 мин — вывод в файл и хвостить (Out-File + tail,
  иначе теряется с таймаутом команды). Справочник % брака — ДОЛЯ (0.05 =
  5%), не проценты: при живой приёмке проверять ввод (экран строится по
  /meta, свой фронт не писался). Смоук/ui-check — слой ПРОТОТИПА (023):
  033 в него не добавлялся, новые колонки и UX проверяются npm-тестами
  продукта; расширять прототип имеет смысл только если владелец захочет
  живую демонстрацию пачки Э2-3 до MR.
```

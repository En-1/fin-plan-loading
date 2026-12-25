# Заморозка и передача — фича `038` (волна правок живой приёмки 033)

Бриф-спецификация: [docs/task-specs/038-acceptance-wave.task-spec.md](../task-specs/038-acceptance-wave.task-spec.md).
Решения владельца в брифе: П.7 — вариант Б (сервер не трогать), «Шаблон» — без изменений.

```text
БАЗА: de5539e (HEAD на старте окна — бриф шага 2; база прототипа брифа — 218bfb6,
      проверена первым действием: предок HEAD)
ФАЗА: реализация, завершена; гейты круга 1 — парный PASS на код-SHA 2e578f4
      (docs/gates/038-verify.md, docs/gates/038-review.md); остаток находок — одной пачкой
      в docs/backlog.md
SHA: 2e578f4 (последний КОД-коммит; диапазон инкремента гейтов — de5539e..2e578f4)
ТЕСТЫ (Linux, дерево кода = 2e578f4; порядок по брифу C6: build → полный pytest → ruff → npm test):
  cd web; npm run build -> чист (tsc --noEmit + vite build, 23.11s)
  env -u PYTHONPATH .venv/bin/python -m pytest -q -> 1122 passed / 0 failed / 0 skipped /
  11 deselected (1611.81s = 26:51; PID 297848, лог _scratch/038/pytest_full.log)
  SKIP: 11 deselected — тесты с маркером slow, отключены addopts "-m 'not slow'"
  (pyproject) — постоянное правило проекта (то же число в заморозках 033 и 036);
  их появление в прогоне = снят маркер или изменён addopts.
  env -u PYTHONPATH .venv/bin/python -m ruff check src tests -> All checks passed!
  cd web; npm test -> 191 pass / 0 fail / 0 skipped
СОСТАВ ЧИСЛА:
  pytest 1122 = 1115 (база — измерена дважды: полный прогон, запущенный на чистом
  дереве de5539e на старте окна, до правок: 1115 passed / 11 deselected, 21:19,
  лог _scratch/038/pytest_base.log; и дерево 62932d0 заморозки 033 — между 62932d0
  и de5539e тесты и код не менялись, git log пуст) + 7 новых:
  4 — tests/test_planning_formulas_038.py (канон окна, снимок §E, инвариант Δ,
  числа приёмки), 3 — tests/test_plan_versions.py; tests/test_planning_formulas_033.py
  изменён без изменения числа (3 → 3).
  npm test 191 = 154 (база) + 37: ordersTotals 5, ordersBlock 4, rollupParity38 3,
  toolbarTips 15, transferZero 4, drafts +4, saveflow +1, exportExcel +1.
СОСТАВ КОММИТА (инкремент de5539e..2e578f4):
  7476dc0 docs(038) — поправки брифа до кода (REQ-1, §E, К1–К3, план задач)
  4638100 docs(038) — решения Р.3 (вариант Б) и Р.5; backlog FR-031
  65f5b1d feat(038) — сервер: src/app/planning/{formulas,screen_version}.py,
  src/app/routers/planning_screen.py; tests/test_planning_formulas_033.py,
  tests/test_plan_versions.py
  266d022 feat(038) — фронт-порты формул: web/src/plan/{formulas,model}.ts,
  web/src/api.ts; tests/golden/screen_release_038_seti_fixture.json,
  tests/test_planning_formulas_038.py, web/src/plan/rollupParity38.test.ts
  2e578f4 feat(038) — таблица, Excel, перенос 0, тулбар: web/src/plan/{OrdersTable,
  Toolbar,InputCells,dialogs}.tsx, {ordersTotals,toolbarTips,drafts,formulas,
  exportExcel,setiFixture.testkit}.ts, screen.css, web/src/pages/PlanOutputPage.tsx,
  web/tsconfig.json; тесты ordersTotals, ordersBlock, exportExcel, toolbarTips,
  transferZero, drafts, saveflow
СДЕЛАНО: по предметам П.1–П.8 брифа.
  П.1 — разрез пар «направление × группа»: сервер pair_calc / pair_output,
  basis_repro_pairs в GET release-plan; фронт — строки групп в ordersTotals.ts;
  Excel — те же клетки (лист «Заказы»).
  П.2 — итог направления только золото: сервер direction_totals по золотым парам
  (release_plan, basis_repro); фронт — buildOrdersLines / rowsTotals, строки
  «в т.ч. серебро» и «ИТОГО (золото)» при любом положении «Подряд / Серебро»;
  Excel — те же числа. Вторая таблица («Выпуск по группам») не менялась.
  П.3 — brak(X): месяц закрыт → факт, иначе max(факт, Запуск × %): сервер
  working_brak, фронт workingBrak.
  П.4 — basis_repro_sums каноническим окном от месяца as_of слепка версии
  (canonical_repro_window), итоги — по исходному пересечению; тест D2.
  П.5 — кнопка «Выпуск» после «Серебро», умолчание скрыт, ключ К2
  fin_plan_release_block (useLocalStorage); Excel следует за кнопкой: скрыт —
  трёх колонок нет.
  П.6 — тулбар: точки статуса в полях «Базис»/«Версия», кнопки-иконки 28×28 с
  aria-label, бейдж числа, тексты тултипов — toolbarTips.ts. «Шаблон» — без
  изменений (решение владельца 25.12).
  П.7 — ввод 0 в перенос по таблице Р.3 (вариант Б): applyTransferClear (drafts.ts),
  кнопка «Убрать перенос» в редакторе, transferZero.test.ts; строкой переноса 0 не
  уходит; сервер не тронут, серверные тесты «0 отвергается» без изменений.
  П.8 — одно правило золота/серебра: фронт isGoldGroup (справочник metal ∪ пары
  базиса) для фильтра, итогов и Excel; сервер — gold из операндов записи. Правило
  одно, портов два (TS и Python); паритет держит общая фикстура §E.
  REQ-1 (до кода): верное Δвып окна А — 3 518,46 = 298,84 + 3 219,62 (недобор
  декабря, которого в окне B нет), Δзак — 298,84; после П.2 Δзак «Сетей» = 200,00
  (98,84 — серебро-группа 00006).
НЕ СДЕЛАНО: живая приёмка — владелец; MR и деплой — владелец. F21 — вне брифа.
  Таблица (OrdersTable) не рендерится в наборе — см. ГРАБЛИ 1.
НЕ ПОКРЫТО НА SQLITE (запись брифа C6): чтение basis_repro на боевых объёмах
  MS SQL (слепок 66, батч 26, версия 35) — окно репро добавляет месяц к
  load_operands; производительность и план запроса видны только на MS SQL.
  Числа §E на реальных слепках — живая приёмка владельца.
ОТЛОЖЕНО (строки в docs/backlog.md, не работа окна):
  web/src/plan/exportExcel.ts:331-332 — у серебро-строк Excel пишет 0 в «Коррект
  ручная», экран показывает значение (REQ-6 покрывал только суммы); найдено при
  переводе листа на общий читатель, поведение сохранено как было.
  FR-031 — кнопка «Откатить» сохранённого переноса получает 422 на бою; решение
  владельца: сервер не трогать (строка backlog с решением — 4638100).
ОТКРЫТО: must-fix нет. Остаток после парного PASS (не правится, одной пачкой в docs/backlog.md):
  review should-fix 5 (SF-1…SF-5), nit 8 (N-1…N-8); verify deferred 5 (V-1…V-5).
  Два вопроса владельцу: V-4 — показывать ли строку золотой группы с запуском без строки
  заказов (итог направления не сходится с суммой видимых строк); V-5 — позиция блока «Выпуск»
  в Excel (сейчас E–G, перед полями месяцев; на экране — последние колонки).
  Для планирующего чата: V-1 — бриф Р.1 «тест фиксирует 3 518,46» против фактических
  3 486,81 (все) / 3 387,97 (золото) после П.3.
ДАЛЬШЕ: цикл гейтов speckit-gate-loop завершён парным PASS круга 1 на de5539e..2e578f4
  (поверх — только docs-only). Дальше — живая приёмка владельца: кнопка «Выпуск» (скрыт/показан,
  ключ переживает перезагрузку), фильтр «Серебро» не меняет итог направления,
  Excel при скрытом и показанном блоке, ввод 0 в перенос — четыре состояния
  таблицы Р.3, тулбар на 1920 и 1280; MR и деплой — владелец.
ГРАБЛИ:
  1. Node не исполняет .tsx (набор — node --test): таблица проверена статическими
     контрактами исходников и CSS (ordersBlock.test.ts) и чистой функцией чисел
     (ordersTotals.test.ts); раскладка — только живой приёмкой.
  2. «Расч. выпуск» направления ≠ Σ строк групп, когда золотая группа базиса без
     строки заказов (запуск без заявок): в фикстуре экспорта Розница × 00005 даёт
     +12 000 только в итоге направления.
  3. В Excel итоговые строки слиты A:B — getCell(r, 2) возвращает текст первой
     клетки: поиск «направление × группа» находит и итоговую строку; искать по
     точной метке.
```

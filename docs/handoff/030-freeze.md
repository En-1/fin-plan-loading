# Заморозка и передача — окно `030` (волна живой приёмки 027)

```text
БАЗА: 63db33e (HEAD на старте окна; подтверждена первым действием)
ФАЗА: реализация, завершена
SHA: 6e1b61b (диапазон инкремента — 63db33e..6e1b61b)
ТЕСТЫ: .venv/Scripts/python -m pytest -q -> 1033 passed / 0 skipped / 11 deselected (slow)
  ruff check src tests -> чист
  cd web; npm test -> 86 pass / 0 fail; npm run build -> чист (tsc+vite)
  node specs/023-e2-design/design/smoke.js -> ok 697 / fail 0
  node specs/023-e2-design/design/ui-check.js -> 45 steps / fails 0
SKIP: 0; deselect 11 — маркер slow, состав неизменен с 029
СОСТАВ ЧИСЛА: pytest 1033 = 1016 (база 63db33e) + 17 новых (П.1 stale-регресс ×2; П.2 знак
  корректировок: валидация + миграция 0018 + golden negative; П.7 r2-half-probes ×1; П.8
  empty-basis ×1; прочие — тесты П.2/П.3 фронт-сервер); npm 86 = 80 + 6 (П.3–П.6, П.7
  rollupParity, П.8 exportExcel-ГФП); ui-check 41 -> 45 (+4 шага П.5/П.6); смоук 697 — без
  изменений (числа не тронуты)
СОСТАВ КОММИТА: src/app/declared_inputs/{models,writer? нет — models}.py, src/app/routers/
  declared_inputs.py, src/db/models.py, migrations/versions/0018_declared_mass_sign.py,
  tests/{test_declared_inputs_write,test_declared_inputs_golden,
  test_migration_0018_declared_mass_sign,test_migration_0013_declared_inputs,
  test_plan_versions,test_planning_formulas_golden}.py, tests/golden/
  {declared_inputs_write_payload_negative_correction,r2_half_probes,
  gfp_fallback_scenario}.json, web/src/plan/{formulas.ts,model.ts,OrdersTable.tsx,
  OutputTable.tsx,saveflow.ts,dialogs.tsx,SaveDialogs.tsx,ui-check-скрипты? — design/ui-check.js,
  rollupParity.test.ts,saveflow.test.ts,exportExcel.test.ts}, specs/019-declared-inputs/
  {spec,data-model}.md, specs/023-e2-design/design/{spec.md,prototype.html,ui-check.js}
СДЕЛАНО: П.1 stale-фикс (4d9a81e: id != basis.id — вечный 409 закрыт, +2 теста);
  П.2 минус-корректировки (340078d: знак у period==request_period, переносы > 0, отмена 0;
  миграция 0018 знака declared_input_row — бриф поправлен ДО кода, d486161: скрытый CHECK
  mass_g >= 0 опроверг «миграций нет»); П.3 кнопка ⟲ «выровнять перезаказ» (c9d1fb1: пара
  черновиков X+/X+1−, только открытый X+1 в окне); П.4 основание опционально (e7989bd:
  unnamed-блок снят, поле осталось); П.5 серебро-ввод Q4 «разрешить» (4e93648: блок снят,
  «не в ИТОГО» сохранён, ui-check +4); П.6 тултип ⋯ (df03051: клик ⋯ — только редактор,
  JsTip не висит); П.7 r2-паритет (702bac5: фронт half-up без float-шума, 10 проб половинок
  — backlog 230); П.8 ГФП-фолбэк единый (f7fc9b6: фронт повторяет сервер, паритет — backlog
  239); П.9 км-агрегат fmtC (6e1b61b — backlog 205).
НЕ СДЕЛАНО: —
ОТЛОЖЕНО: прототип 023 рендерит км-клетки/агрегат в 2 знаках — решение 025 «0 знаков» в
  прототип не портировано (прод консистентен сам с собой) → backlog (синхронизация прототипа);
  out/ не в .gitignore (untracked-мусор артефактов) → backlog-гигиена (уже помечался 025
  «вне инкремента»)
ОТКРЫТО: до гейт-прогона — см. вердикты docs/gates/030-{verify,review}.md
ДАЛЬШЕ: гейты verify+review на дифе 63db33e..6e1b61b по ЭТОЙ заморозке; при PASS:
  деплой — человек (миграция 0018 на копии app_fin_plan_db — CHECK-замена WITH CHECK на
  живых строках входов; строк 0 — тривиально) → владелец возвращается на форму: живая приёмка
  027 продолжается (п.2 правки → «Сохранить» → п.3 идемпотентный повтор; числа = свёртке);
  затем окно 028 (бриф готов; ВАЖНО: его пункт П.2 «миграция 0018-сид Выставка» сдвигается
  на 0019 — номер 0018 занят знаком П.2 ЭТОГО окна; правку брифа 028 внести при запуске);
  после деплоя 028 — приёмка Э2-1 пп. 18–37 одним взглядом → свёртки Э2-1/Э2-2. Backlog:
  после PASS пометить закрытие записей 205/230/239 (бриф §«Откуда читать»).
ГРАБЛИ: (1) у declared_input_row сидел скрытый CHECK mass_g >= 0 — «миграций нет» в брифе
  опровергалось кодом: правка брифа ДО кода (d486161) — рабочий паттерн; (2) номер миграции
  0018 занят — бриф 028 переходит на 0019 при запуске; (3) лимит среды исполнителя — 4 узких
  мандата «довести до фиксации» подряд (паттерн 029), закладывать в планы больших окон.
```

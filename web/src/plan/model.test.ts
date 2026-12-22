// Тесты адаптера снимка (model.ts) волны 031: П.1 — столбец «ЗяУтв» (метка
// столбца — из брифа; вид регистра и производная PQ А3:27 — «ЗаяУтв») направлений
// «Остатки…» = ΣФактПлан − ΣФактБрак клетки (PQ А3, PowerQuery.txt:21-27),
// заявки вида «ЗаяУтв» этих направлений не читаются (не выводятся и в столбец
// не входят; «ЗяУтв» как вид регистра не существует — в PQ 0 вхождений);
// прочие направления — Σ заявок как раньше. П.2 — годовой ПО ГОДУ МЕСЯЦА окна
// (переходящее окно читает годовые обоих своих годов) — повтор сервера
// (screen_version.load_operands / release_plan: annual_batches по годам).
// Паритет констант фронта с vitrine.py — тест литералов (дублируем ЗНАЧЕНИЕМ,
// не ссылкой: фронт и сервер не делят модуль).

import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import type { FactItem, PlanRowItem, ReleasePlanSnapshot } from "../api.ts";
import { r2, computeAll, type ManualInputs } from "./formulas.ts";
import { buildScreenModel, HIDDEN_GROUPS, OST_DIRECTIONS } from "./model.ts";

// ─── Фикстуры ─────────────────────────────────────────────────────────────────

const NO_MANUAL: ManualInputs = { corrections: [], transfers: [] };

const f = (
  direction: string,
  group: string,
  period: string,
  source_code: string,
  mass_g: string,
): FactItem => ({ direction, analytic_group_code: group, period, source_code, mass_g });

const row = (
  direction_code: string,
  analytic_group_code: string,
  period: string,
  mass_g: string,
): PlanRowItem => ({ direction_code, analytic_group_code, period, mass_g });

function snap(facts: FactItem[], extra?: {
  window?: string[];
  annual?: PlanRowItem[];
  basisPlan?: PlanRowItem[];
  scrapRates?: Record<string, string>;
}): ReleasePlanSnapshot {
  return {
    snapshot: { capture_id: 57, as_of: "2026-12-08T18:00:00", row_count: facts.length, grain: "direction|group|period|source" },
    captures: [],
    window: extra?.window ?? ["2026-12-01", "2027-01-01"],
    basis: { selected: null, versions: [] },
    annual_batches: [],
    directions: [
      { channel: "ВЭД", name: "Клиенты ВЭД" },
      { channel: "ОСП", name: "Остатки Выст" },
      { channel: "ОПТ остатки", name: "Остатки ОСП" },
    ],
    groups: [
      { code: "00001", name: "Бриллианты", metal: "Золото" },
      { code: "00005", name: "Цепи", metal: "Золото" },
    ],
    scrap_rates: extra?.scrapRates ?? {},
    facts,
    declared_current: [],
    transfers: [],
    basis_plan: extra?.basisPlan ?? [],
    annual_plan: extra?.annual ?? [],
  };
}

const rowOf = (m: ReleasePlanSnapshot, direction: string, group: string) =>
  m.input.rows.find((r) => r.direction === direction && r.group === group);

// ─── П.1: ЗяУтв «Остатков…» = запуск − брак; заявки не читаются ────────────────

test("031/П.1: ЗяУтв «Остатков…» = ΣФактПлан − ΣФактБрак клетки; заявки не читаются", () => {
  // Зеркало серверного теста test_ost_zaya_utv_is_launch_minus_brak (pytest):
  // заявки 99/55 (вид «ЗаяУтв») — нигде; Выст = 40 − 10; ОСП = 25 − 0 (пара —
  // одним запуском); прочее направление — без изменений (Σ заявок = 100).
  const m = buildScreenModel(snap([
    f("Остатки Выст", "00001", "2026-12-01", "ЗаяУтв", "99.000"),
    f("Остатки ОСП", "00005", "2026-12-01", "ЗаяУтв", "55.000"),
    f("Остатки Выст", "00001", "2026-12-01", "ФактПлан", "40.000"),
    f("Остатки Выст", "00001", "2026-12-01", "ФактБрак", "10.000"),
    f("Остатки ОСП", "00005", "2026-12-01", "ФактПлан", "25.000"),
    f("Клиенты ВЭД", "00001", "2026-12-01", "ЗаяУтв", "100.000"),
  ]));
  const ostV = rowOf(m, "Остатки Выст", "00001")!;
  assert.ok(ostV, "строка Остатки Выст × Бриллианты — из запуска/брака");
  assert.equal(ostV.months["2026-12-01"]?.zayaUtv, 30);
  assert.equal(ostV.months["2026-12-01"]?.zayaUtvD, null, "ЗаяУтвД «Остатков…» не читается");
  assert.equal(ostV.months["2027-01-01"]?.zayaUtv, null, "нет ни запуска, ни брака — NULL («—»)");
  const ostO = rowOf(m, "Остатки ОСП", "00005")!;
  assert.ok(ostO, "строка Остатки ОСП × Цепи");
  assert.equal(ostO.months["2026-12-01"]?.zayaUtv, 25);
  const ved = rowOf(m, "Клиенты ВЭД", "00001")!;
  assert.equal(ved.months["2026-12-01"]?.zayaUtv, 100, "прочие направления — Σ заявок как раньше");
  // Заявки «ЗаяУтв» «Остатков…» не читаются: их массы — нигде.
  for (const r of m.input.rows) {
    assert.notEqual(r.months["2026-12-01"]?.zayaUtv, 99);
    assert.notEqual(r.months["2026-12-01"]?.zayaUtv, 55);
  }
});

test("031/П.1: строка «Остатков…» из заявки ЗаяУтв НЕ создаётся (не выводится)", () => {
  // Только заявка «ЗаяУтв» направления «Остатки…»: сервер пропускает её целиком
  // (continue) — строки нет; фронт — тем же правилом (не выводится и в столбец).
  const m = buildScreenModel(snap([
    f("Остатки Выст", "00001", "2026-12-01", "ЗаяУтв", "28428.140"),
    f("Клиенты ВЭД", "00001", "2026-12-01", "ЗаяУтв", "100.000"),
  ]));
  assert.equal(rowOf(m, "Остатки Выст", "00001"), undefined, "строки из заявки нет");
  assert.ok(rowOf(m, "Клиенты ВЭД", "00001"), "прочие направления — как раньше");
});

test("031/П.1: контрольные числа слепка 57 — Выст 26 232,95 / ОСП 100 549,86", () => {
  // Живые контрольные из брифа 031 (слепок 57): столбец после правки.
  const m = buildScreenModel(snap([
    f("Остатки Выст", "00001", "2026-12-01", "ФактПлан", "30590.080"),
    f("Остатки Выст", "00001", "2026-12-01", "ФактБрак", "4357.130"),
    f("Остатки ОСП", "00005", "2026-12-01", "ФактПлан", "111599.550"),
    f("Остатки ОСП", "00005", "2026-12-01", "ФактБрак", "11049.690"),
  ]));
  assert.equal(rowOf(m, "Остатки Выст", "00001")!.months["2026-12-01"]?.zayaUtv, 26232.95);
  assert.equal(rowOf(m, "Остатки ОСП", "00005")!.months["2026-12-01"]?.zayaUtv, 100549.86);
});

test("031/П.1: запуск «Остатков…» создаёт строку и работает в «Запущено/Брак» групп", () => {
  const m = buildScreenModel(snap([
    f("Остатки Выст", "00001", "2026-12-01", "ФактПлан", "40.000"),
    f("Остатки Выст", "00001", "2026-12-01", "ФактБрак", "10.000"),
  ]));
  const g = m.input.groups.find((x) => x.group === "00001")!;
  // 028/П.8: месячная запись группы несёт bp — «Итого»-строку базиса (null — нет).
  assert.deepEqual(g.months["2026-12-01"], { zap: 40, brak: 10, god: null, bp: null });
});

// ─── П.2: годовой ПО ГОДУ МЕСЯЦА окна ─────────────────────────────────────────

test("031/П.2: переходящее окно — годовой своего года в каждом месяце (pp ГФП-фолбэк)", () => {
  // Зеркало серверного теста (test_planning_screen, батчи 210/203): окно
  // ноя-26…фев-27; годовой-2026 несёт 2026-месяцы, годовой-2027 — 2027-е.
  // Снимок отдаёт ЕДИНЫЙ annual_plan (строки обоих годов, окно режет по месяцам).
  const m = buildScreenModel(
    snap([], {
      window: ["2026-11-01", "2026-12-01", "2027-01-01", "2027-02-01"],
      annual: [
        row("ВЭД", "00001", "2026-11-01", "110.00"), // годовой-2026
        row("ВЭД", "00001", "2026-12-01", "111.00"), // годовой-2026
        row("ВЭД", "00001", "2027-01-01", "700.00"), // годовой-2027
        row("ВЭД", "00001", "2027-02-01", "701.00"), // годовой-2027
      ],
    }),
  );
  assert.equal(m.ppFromAnnual, true, "базиса нет — ГФП-фолбэк (В6)");
  const ved = rowOf(m, "Клиенты ВЭД", "00001")!;
  assert.equal(ved.months["2026-11-01"]?.planPrev, 110);
  assert.equal(ved.months["2026-12-01"]?.planPrev, 111);
  assert.equal(ved.months["2027-01-01"]?.planPrev, 700);
  assert.equal(ved.months["2027-02-01"]?.planPrev, 701);
  // «Год ФП» стр. 2 — тоже по году месяца: 2026-месяцам от годового-2026.
  const g = m.input.groups.find((x) => x.group === "00001")!;
  assert.equal(g.months["2026-12-01"]?.god, 111);
  assert.equal(g.months["2027-02-01"]?.god, 701);
});

test("031/П.2: месяц без годового СВОЕГО года — пусто, чужим годовым не эмулируется", () => {
  // Только годовой-2027 (батч 203 живого дефекта 08.12): 2026-месяцам — NULL,
  // 2027-м — свой. Инверсия latest-подбора «один на всё окно» закрыта.
  const m = buildScreenModel(
    snap([], {
      window: ["2026-11-01", "2026-12-01", "2027-01-01"],
      annual: [row("ВЭД", "00001", "2027-01-01", "700.00")],
    }),
  );
  const ved = rowOf(m, "Клиенты ВЭД", "00001")!;
  assert.equal(ved.months["2026-11-01"]?.planPrev, null);
  assert.equal(ved.months["2026-12-01"]?.planPrev, null);
  assert.equal(ved.months["2027-01-01"]?.planPrev, 700);
});

// ─── Паритет констант с сервером (тест литералов) ─────────────────────────────

test("паритет литералов: OST_DIRECTIONS/HIDDEN_GROUPS = константы vitrine.py", () => {
  // Фронт дублирует ЗНАЧЕНИЕМ, не ссылкой; соответствие держит этот тест.
  const py = readFileSync(
    fileURLToPath(new URL("../../../src/app/planning/vitrine.py", import.meta.url)),
    "utf-8",
  );
  const extract = (name: string): string[] => {
    const m = py.match(new RegExp(`${name}[^=]*=\\s*frozenset\\(\\{([^}]*)\\}\\)`, "s"));
    assert.ok(m, `константа ${name} не найдена в vitrine.py`);
    return [...m[1].matchAll(/["']([^"']+)["']/g)].map((x) => x[1]);
  };
  const ostNames = extract("OST_DIRECTION_NAMES");
  const hidden = extract("HIDDEN_GROUPS");
  assert.deepEqual([...OST_DIRECTIONS].sort(), [...ostNames].sort(), "OST_DIRECTIONS = OST_DIRECTION_NAMES");
  assert.deepEqual([...HIDDEN_GROUPS].sort(), [...hidden].sort(), "HIDDEN_GROUPS совпадают значением");
});


// ─── 028/П.8: «Изм от» от «Итого»-строк базиса (план ВЫПУСКА) ────────────────

test("028/П.8: bp группы = «Итого»-строка базиса, НЕ Σ направленческих строк (кейс 502.18)", () => {
  // Живой кейс 07.12 (батч 19, слепок 54, ноя 2026, группа 00001): базис несёт
  // направленческие строки (план ЗАКАЗОВ, Σ 20267.95) и «Итого»-строку 15831.98
  // (план ВЫПУСКА). Дефект: bp = Σ план-прошлых строк → «Изм от» −3933.79
  // (вычтен план заказов). Правка: bp = «Итого»-строка → 502.18.
  const m = buildScreenModel({
    ...snap([], {
      window: ["2026-11-01", "2026-12-01"],
      basisPlan: [
        row("ВЭД", "00001", "2026-11-01", "7525.30"),
        row("Розница", "00001", "2026-11-01", "12742.65"),
        row("Итого", "00001", "2026-11-01", "15831.98"),
        row("Итого", "00001", "2026-12-01", "16000.00"),
      ],
    }),
    // Базис ВЫБРАН (иначе ppFromAnnual=true: «ПП от годового», «Изм от» пуст).
    basis: {
      selected: {
        load_batch_id: 101,
        loaded_at: "2026-11-21T10:00:00",
        param_year: 2027,
        param_plan_kind: "Оперативный",
        as_of: "2026-11-20",
        source_file: "operational.xlsx",
        capture_id: 54,
      },
      versions: [],
    },
    // «Розница» нужна в каноне направлений: строки таблицы строятся только по
    // известным витрине направлениям (dirOrder) — иначе строки плана базиса
    // по ней не порождаются и «План прошлый» не проверить.
    directions: [
      { channel: "ВЭД", name: "Клиенты ВЭД" },
      { channel: "Розница", name: "Розница" },
      { channel: "ОСП", name: "Остатки Выст" },
      { channel: "ОПТ остатки", name: "Остатки ОСП" },
    ],
  });
  assert.equal(m.ppFromAnnual, false, "базис выбран — ПП строк от базиса (стр. 1 не тронута)");
  const g = m.input.groups.find((x) => x.group === "00001")!;
  assert.ok(g, "группа 00001 есть");
  assert.equal(g.months["2026-11-01"]?.bp, 15831.98, "bp = «Итого»-строка базиса");
  assert.equal(g.months["2026-12-01"]?.bp, 16000.0);
  // НЕ Σ план-прошлых строк (направления 7525.30 + 12742.65 = 20267.95) —
  // регресс старой формулы ловит именно это число.
  assert.notEqual(g.months["2026-11-01"]?.bp, 20267.95);
  // «Изм от» (CmpTable) = ОПЕР − bp: живой ОПЕР 16334.16 → 502.18; старое
  // поведение (−3933.79) — на память, чтобы возврат был заметен.
  const bp = g.months["2026-11-01"]?.bp ?? 0;
  assert.equal(r2(16334.16 - bp), 502.18);
  assert.equal(r2(16334.16 - 20267.95), -3933.79);
  // Месяц без «Итого»-строки базиса — bp null («—»), не 0.
  assert.equal(m.input.groups.find((x) => x.group === "00005")!.months["2026-11-01"]?.bp, null);
  // «План прошлый» стр. 1 НЕ изменился: строки — по направлениям базиса.
  const ved = rowOf(m, "Клиенты ВЭД", "00001")!;
  assert.equal(ved.months["2026-11-01"]?.planPrev, 7525.3);
  const roz = rowOf(m, "Розница", "00001")!;
  assert.equal(roz.months["2026-11-01"]?.planPrev, 12742.65);
});

// ─── 033/REQ-3+REQ-4 (review к.1, must_fix): ставки справочника доходят до расчёта ──

test("033/REQ-3+REQ-4: scrap_rates снимка → scrapRates расчёта; брак месяца as_of = max(факт, запуск × %)", () => {
  // Слепок as_of 2026-12-08 → месяц as_of 2026-12 (в окне). Запуск 200, факт брака 20,
  // ставка 00001 = «0.1500» (строка Decimal с сервера) → прогноз 30 > факт → рабочее = 30,
  // тултип «факт 20 · прогноз 30». Прежде scrapRates было жёстко {} — ставка терялась:
  // brak 20, прогноз 0 (must_fix review к.1, docs/gates/033-review.md).
  const launch = [
    f("Клиенты ВЭД", "00001", "2026-12-01", "ФактПлан", "200.000"),
    f("Клиенты ВЭД", "00001", "2026-12-01", "ФактБрак", "20.000"),
  ];
  const withRate = buildScreenModel(snap(launch, { scrapRates: { "00001": "0.1500" } }));
  assert.equal(withRate.input.scrapRates?.["00001"], 0.15, "ставка из снимка — числом");
  assert.equal(withRate.input.asOfMonth, "2026-12-01");
  const calc = computeAll(withRate.input, NO_MANUAL, [false, true]).groups.get("00001")![0];
  assert.equal(calc.brak, 30, "брак месяца as_of — рабочее значение max(факт 20; 200 × 0.15)");
  assert.notEqual(calc.brakForecast, 0, "прогноз в тултипе не нулевой");
  assert.equal(calc.brakForecast, 30);
  assert.equal(calc.brakFact, 20);
  assert.equal(calc.zmb, 170, "ПВ считается по рабочему браку: 200 − 30");

  // Справочник пуст (ставки нет) — как прежде: 0%, рабочее = факт, прогноз 0.
  const noRate = buildScreenModel(snap(launch));
  assert.deepEqual(noRate.input.scrapRates ?? {}, {}, "без записей в справочнике — пусто (0%)");
  const calc0 = computeAll(noRate.input, NO_MANUAL, [false, true]).groups.get("00001")![0];
  assert.equal(calc0.brak, 20);
  assert.equal(calc0.brakForecast, 0);
  assert.equal(calc0.zmb, 180);
});

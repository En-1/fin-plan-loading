// Тесты формул витрины «План выпуска» (REQ-4): node:test, без новых пакетов — Node v24+
// запускает `.ts` нативно. Кейсы — перенос смоука прототипа 023 (итерация 7): M0+M1
// (влитие недобора), перезаказ (отрицательное ЕщеЗаяв честно), ручные замки, конвенция
// переноса ±, балансы, NULL ≠ 0, тултипы стр. 2 и пример владельца 46 681,06 + 5 000 = 51 681,06.

import { test } from "node:test";
import assert from "node:assert/strict";

import {
  balSignal,
  buildTransferDraft,
  cmpTipData,
  computeAll,
  correctionValue,
  fmt,
  fmtC,
  pvChange,
  kgC,
  r2,
  transferCell,
  type GroupInput,
  type ManualInputs,
  type OrdersRowInput,
  type ScreenInput,
} from "./formulas.ts";

const MONTHS = ["2026-10", "2026-11", "2026-12", "2027-01"];
const DEF_LOCKS = [false, false, true, true]; // «сегодня» — 19.11.2026: окт/ноя закрыты, дек/янв открыты

const GOLD = ["00001", "00002", "00005"]; // Бриллианты, Массовка, Цепи
const GROUPS_ALL = [...GOLD, "00006"]; // + Серебро

function m(
  planPrev: number | null,
  zayaUtv: number | null,
  zayaUtvD: number | null,
  ost: number | null,
): { planPrev: number | null; zayaUtv: number | null; zayaUtvD: number | null; ost: number | null } {
  return { planPrev, zayaUtv, zayaUtvD, ost };
}

function rowOf(
  direction: string,
  group: string,
  perMonth: { planPrev: number | null; zayaUtv: number | null; zayaUtvD?: number | null; ost?: number | null }[],
  nesogl: number | null = null,
): OrdersRowInput {
  const months: Partial<Record<string, typeof perMonth[number]>> = {};
  perMonth.forEach((v, i) => {
    months[MONTHS[i]] = m(v.planPrev, v.zayaUtv, v.zayaUtvD ?? null, v.ost ?? null);
  });
  return { direction, group, nesogl, months };
}

const FIXTURE_ROWS: OrdersRowInput[] = [
  // Бриллианты: остаток заявки за ноя — пример владельца (⟲ База редактора переноса).
  rowOf("Розница", "00001", [
    { planPrev: 1000, zayaUtv: 1000 },
    { planPrev: 2000, zayaUtv: 2000, ost: 46681.06 },
    { planPrev: 3000, zayaUtv: 3000 },
    { planPrev: 4000, zayaUtv: 4000 },
  ]),
  // Массовка: недобора нет, перезаказ в дек + сохранённая корректировка −12 000.
  rowOf("Клиенты Сетевики", "00002", [
    { planPrev: 50000, zayaUtv: 50000 },
    { planPrev: 60000, zayaUtv: 60000 },
    { planPrev: 33000, zayaUtv: 40000 },
    { planPrev: 70000, zayaUtv: 200 },
  ]),
  // Цепи (Розница): недобор ноября 3 000 (кейс M0+M1), остатки только ноя, ЗаяНеСогл есть.
  rowOf("Розница", "00005", [
    { planPrev: 10000, zayaUtv: 10000 },
    { planPrev: 20000, zayaUtv: 17000, ost: 5000 },
    { planPrev: 30000, zayaUtv: 7500 },
    { planPrev: 40000, zayaUtv: 1000 },
  ], 500),
  rowOf("Клиенты Сетевики", "00005", [
    { planPrev: 8000, zayaUtv: 8000 },
    { planPrev: 9000, zayaUtv: 9000 },
    { planPrev: 10000, zayaUtv: 10000 },
    { planPrev: 11000, zayaUtv: 11000 },
  ]),
  rowOf("Е-ком", "00006", [
    { planPrev: 9000, zayaUtv: 9000 },
    { planPrev: 9500, zayaUtv: 9500 },
    { planPrev: 10000, zayaUtv: 6000 },
    { planPrev: 10500, zayaUtv: 300 },
  ]),
];

function g(
  group: string,
  zap: (number | null)[],
  brak: (number | null)[],
  god: (number | null)[],
): GroupInput {
  const months: Partial<Record<string, { zap: number | null; brak: number | null; god: number | null }>> = {};
  MONTHS.forEach((k, i) => {
    months[k] = { zap: zap[i], brak: brak[i], god: god[i] };
  });
  return { group, months };
}

const FIXTURE_GROUPS: GroupInput[] = [
  g("00001", [800, 1600, 2400, 3200], [8, 16, 24, 0], [900, 1800, 2700, null]), // год 2027 отсутствует → NULL
  g("00002", [40000, 50000, 26000, 70000], [400, 500, 260, 0], [45000, 55000, 30000, null]),
  g("00005", [9000, 18000, 27000, 36000], [90, 180, 270, 0], [9500, 19000, 28000, null]),
  g("00006", [8000, 8000, 5000, 3000], [80, 80, 50, 0], [8500, 8500, 5500, null]),
];

const SCREEN: ScreenInput = { months: MONTHS, rows: FIXTURE_ROWS, groups: FIXTURE_GROUPS };

const MANUAL: ManualInputs = {
  corrections: [
    {
      direction: "Клиенты Сетевики",
      group: "00002",
      month: "2026-12",
      value: -12000,
      basis: "Отказ менеджера от позиций, письмо от 16.11",
    },
  ],
  transfers: [
    {
      group: "00005",
      from: "2026-11",
      to: "2026-12",
      mass: 85000,
      basis: "Недовыпуск цепного цеха, согласовано с ПДО 14.11",
    },
    {
      group: "00002",
      from: "2026-12",
      to: "2027-01",
      mass: 40000,
      basis: "Перенос годового баланса, ПДО 15.11",
    },
  ],
};

const EPS = 0.011;
const V = computeAll(SCREEN, MANUAL, DEF_LOCKS, "2026-12"); // отнесение = дек (дефолт В10: первый открытый)
const rc = (dir: string, group: string) => V.rowCalc.get(`${dir}|${group}`)!;

test("закрытый месяц: ЕщеЗаяв = 0,00 (месяц материализован)", () => {
  for (const row of FIXTURE_ROWS) {
    assert.equal(rc(row.direction, row.group)[0].ez, 0);
    assert.equal(rc(row.direction, row.group)[1].ez, 0);
  }
});

test("первый открытый M1: недобор последнего закрытого M0 вливается (M0+M1)", () => {
  const rcChain = rc("Розница", "00005");
  // [ПП(ноя)+ПП(дек)] − [ЗУ(ноя)+ЗУ(дек)] + КМ(дек) = (20000+30000) − (17000+7500) = 25500
  assert.ok(Math.abs(rcChain[2].ez - 25500) < EPS);
  // влитие = недобор M0: ez(M1) − обычная формула = ПП(ноя) − ЗУ(ноя) = 3000
  const usual = r2(30000 - 7500);
  assert.ok(Math.abs(rcChain[2].ez - usual - 3000) < EPS);
  // строка без недобора — формула M0+M1 даёт то же, что и обычная (недобор 0)
  const rcB = rc("Розница", "00001");
  assert.ok(Math.abs(rcB[2].ez - 0) < EPS);
});

test("перезаказ: отрицательное ЕщеЗаяв честно, без клиппинга", () => {
  const ez = rc("Клиенты Сетевики", "00002")[2].ez;
  // ПП(дек) − ЗУ(дек) + КМ = 33000 − 40000 − 12000 = −19000
  assert.equal(ez < 0 && Math.abs(ez - -19000) < EPS, true);
  assert.equal(fmt(-19000), "-19 000,00"); // знак — ASCII «-», тысячи — неразрывный пробел
});

test("План новый = ЗаяУтв + ЕщеЗаяв; Σ строк = значение группы", () => {
  for (const [dir, group] of FIXTURE_ROWS.map((r) => [r.direction, r.group] as const)) {
    const per = rc(dir, group);
    per.forEach((c) => {
      assert.ok(Math.abs(c.pn - ((c.zu ?? 0) + c.ez)) < EPS);
    });
  }
  for (const gInput of FIXTURE_GROUPS) {
    MONTHS.forEach((_, mi) => {
      let s = 0;
      for (const row of FIXTURE_ROWS.filter((r) => r.group === gInput.group)) {
        s += rc(row.direction, row.group)[mi].pn;
      }
      assert.ok(Math.abs(s - V.groups.get(gInput.group)![mi].pn) < EPS, `group pn ${gInput.group} m${mi}`);
    });
  }
});

test("корректировка входит в ЕщеЗаяв открытого месяца; NULL-политика: ost только ноя", () => {
  // без корректировки было бы −7000; сохранённая −12000 сдвигает до −19000
  assert.ok(Math.abs(rc("Клиенты Сетевики", "00002")[2].ez + 19000) < EPS);
  // NULL ≠ 0: остатков нет — записи нет; есть — сумма строк группы
  const gChain = V.groups.get("00005")!;
  assert.equal(gChain[0].ost, null);
  assert.equal(gChain[1].ost, 5000);
  assert.equal(gChain[2].ost, null);
  assert.equal(fmt(null), "—");
  assert.equal(fmt(0), "0,00");
});

test("П.9/В5: fmtC — вывод корректировок 0 знаков; ввод и запись в БД — 2 знака (fmt не меняется)", () => {
  const NBSP = " "; // U+00A0 — тысячи, как у fmt
  // дробная часть отбрасывается в показе: 0,95 → «1» (округление к ближайшему)
  assert.equal(fmtC(-12000.95), `-12${NBSP}001`);
  assert.equal(fmtC(12000.4), `12${NBSP}000`);
  assert.equal(fmtC(12000.5), `12${NBSP}001`);
  assert.equal(fmtC(0), "0");
  // NULL ≠ 0 — «—», как у fmt
  assert.equal(fmtC(null), "—");
  assert.equal(fmtC(undefined), "—");
  // базовый формат масс не задет: 2 знака
  assert.equal(fmt(12000.45), `12${NBSP}000,45`);
});

test("П.2/В2: Плановый выпуск = (Запущено − Брак) + Остатки(отнесения) + ЕщеЗаяв + C(X) — независимый пересчёт", () => {
  for (const gInput of FIXTURE_GROUPS) {
    // В9: остатки группы — единая сумма за весь слепок
    let ostTotal = 0;
    let ostAny = false;
    for (const row of FIXTURE_ROWS.filter((r) => r.group === gInput.group)) {
      for (const m of MONTHS) {
        const v = row.months[m]?.ost;
        if (v != null) {
          ostTotal += v;
          ostAny = true;
        }
      }
    }
    MONTHS.forEach((_, mi) => {
      const gc = V.groups.get(gInput.group)![mi];
      const ostIn = MONTHS[mi] === "2026-12" ? r2(ostTotal) : 0;
      const zap = gInput.months[MONTHS[mi]]?.zap ?? 0;
      const brak = gInput.months[MONTHS[mi]]?.brak ?? 0;
      const exp = r2(r2(zap - brak) + ostIn + gc.ez + gc.tr);
      assert.ok(Math.abs(gc.pv - exp) < EPS, `pv ${gInput.group} m${mi}`);
      assert.ok(Math.abs(gc.ostIn - ostIn) < EPS, `ostIn ${gInput.group} m${mi}`);
    });
    assert.ok(
      Math.abs((V.groups.get(gInput.group)![0].ostTotal ?? 0) - (ostAny ? r2(ostTotal) : 0)) < EPS,
      `ostTotal ${gInput.group}`,
    );
  }
});

test("В3 (дефект 2400): pv(X) несёт остатки ⇔ X = месяцу отнесения; показ = формула", () => {
  const rows = [
    rowOf("Розница", "00001", [
      { planPrev: 100, zayaUtv: 100 },
      { planPrev: 200, zayaUtv: 200 },
      { planPrev: 300, zayaUtv: 300, ost: 2400 }, // остатки двух месяцев слепка
      { planPrev: 400, zayaUtv: 400, ost: 1600 },
    ]),
  ];
  const groups = [g("00001", [1000, 2000, 3000, 4000], [0, 0, 0, 0], [null, null, null, null])];
  const scr: ScreenInput = { months: MONTHS, rows, groups };
  const empty: ManualInputs = { corrections: [], transfers: [] };
  // отнесение = дек (В10): вся сумма 4 000 — только в pv(дек)
  const vDec = computeAll(scr, empty, DEF_LOCKS, "2026-12");
  const gDec = vDec.groups.get("00001")!;
  assert.equal(gDec[0].ostTotal, 4000); // колонка «Остатки»: Σ за весь слепок
  assert.equal(gDec[2].ostIn, 4000);
  assert.equal(gDec[3].ostIn, 0); // январские остатки НЕ в pv(янв) молча
  assert.ok(Math.abs(gDec[2].pv - 7000) < EPS); // 3000 + 4 000 + 0 + 0
  assert.ok(Math.abs(gDec[3].pv - 4000) < EPS); // 4000 + 0 — без остатков
  // отнесение = янв: та же Σ 4 000 переезжает в pv(янв), показ синхронен
  const vJan = computeAll(scr, empty, DEF_LOCKS, "2027-01");
  const gJan = vJan.groups.get("00001")!;
  assert.ok(Math.abs(gJan[2].pv - 3000) < EPS);
  assert.ok(Math.abs(gJan[3].pv - 8000) < EPS);
  assert.equal(gJan[3].ostIn, gJan[3].ostTotal); // показ = формула
  // NULL: ни у одной строки остатка нет → ostTotal = null, ostIn = 0 всюду
  const vNone = computeAll(scr, empty, DEF_LOCKS, "2026-12");
  rows[0].months[MONTHS[2]]!.ost = null;
  rows[0].months[MONTHS[3]]!.ost = null;
  const vNull = computeAll({ ...scr, rows }, empty, DEF_LOCKS, "2026-12");
  assert.equal(vNull.groups.get("00001")![0].ostTotal, null);
  assert.equal(vNull.groups.get("00001")![2].ostIn, 0);
  assert.ok(Math.abs(vNull.groups.get("00001")![2].pv - 3000) < EPS);
});

test("П.4/В4: балансы и Δ — золото-группы; серебро видно, в ИТОГО не входит", () => {
  const vGold = computeAll({ ...SCREEN, gold: GOLD }, MANUAL, DEF_LOCKS, "2026-12");
  const vAll = computeAll(SCREEN, MANUAL, DEF_LOCKS, "2026-12");
  for (let mi = 0; mi < MONTHS.length; mi++) {
    let b1 = 0;
    let b2 = 0;
    for (const code of GOLD) {
      const c = vAll.groups.get(code)![mi];
      b1 += c.pn;
      b2 += c.pv;
    }
    assert.ok(Math.abs(vGold.bal[mi].b1 - r2(b1)) < EPS, `b1 m${mi}`);
    assert.ok(Math.abs(vGold.bal[mi].b2 - r2(b2)) < EPS, `b2 m${mi}`);
  }
  // серебро (00006) вносит ненулевые pn/pv → балансы «все группы» различаются
  // с золото-балансами (проверка, что фильтр реально отсекает)
  assert.notEqual(vGold.bal[2].b2, vAll.bal[2].b2);
  assert.notEqual(vGold.bal[2].b1, vAll.bal[2].b1);
  // Δ и расхождение — производные золото-балансов (месяц-к-месяцу)
  assert.ok(Math.abs(vGold.bal[2].d2 - r2(vGold.bal[2].b2 - vGold.bal[1].b2)) < EPS);
  assert.ok(Math.abs(vGold.bal[2].div - r2(vGold.bal[2].d1 - vGold.bal[2].d2)) < EPS);
});

test("балансы: Δ месяц-к-месяцу, расхождение; первый месяц окна — «—» (Q5)", () => {
  assert.equal(V.bal[0].d1, null);
  assert.equal(V.bal[0].d2, null);
  assert.equal(V.bal[0].div, null);
  for (let i = 1; i < V.bal.length; i++) {
    assert.ok(Math.abs(V.bal[i].d1! - r2(V.bal[i].b1 - V.bal[i - 1].b1)) < EPS);
    assert.ok(Math.abs(V.bal[i].d2! - r2(V.bal[i].b2 - V.bal[i - 1].b2)) < EPS);
    assert.ok(Math.abs(V.bal[i].div! - r2(V.bal[i].d1! - V.bal[i].d2!)) < EPS);
  }
  // балансы включают серебро (Σ по всем группам, не только золоту)
  MONTHS.forEach((_, mi) => {
    let b1 = 0;
    let b2 = 0;
    for (const gInput of FIXTURE_GROUPS) {
      b1 += V.groups.get(gInput.group)![mi].pn;
      b2 += V.groups.get(gInput.group)![mi].pv;
    }
    assert.ok(Math.abs(V.bal[mi].b1 - r2(b1)) < EPS);
    assert.ok(Math.abs(V.bal[mi].b2 - r2(b2)) < EPS);
  });
});

test("конвенция переноса: масса M из X в X+1 — в X −M, в X+1 +M (C(X) = ПереносВ − ПереносИз)", () => {
  assert.equal(transferCell("00005", "2026-11", MANUAL.transfers), -85000);
  assert.equal(transferCell("00005", "2026-12", MANUAL.transfers), 85000);
  assert.equal(V.groups.get("00005")![1].tr, -85000);
  assert.equal(V.groups.get("00005")![2].tr, 85000);
});

test("замки ручные: открыть ноя → формула M0+M1 переезжает на ноя, дек — обычный", () => {
  const locks = [false, true, true, true];
  const Vl = computeAll(SCREEN, MANUAL, locks);
  assert.equal(Vl.fo, 1);
  const rcChain = Vl.rowCalc.get("Розница|00005")!;
  // (ПП(окт)+ПП(ноя)) − (ЗУ(окт)+ЗУ(ноя)) = (10000+20000) − (10000+17000) = 3000
  assert.ok(Math.abs(rcChain[1].ez - 3000) < EPS);
  // дек становится обычным месяцем: 30000 − 7500 = 22500
  assert.ok(Math.abs(rcChain[2].ez - 22500) < EPS);
});

test("черновик применяется к витрине сразу (live-пересчёт), перекрывает сохранённое", () => {
  const withDraft: ManualInputs = {
    corrections: [
      ...MANUAL.corrections,
      { direction: "Клиенты Сетевики", group: "00002", month: "2026-12", value: 15000, isDraft: true },
    ],
    transfers: [...MANUAL.transfers],
  };
  const V2 = computeAll(SCREEN, withDraft, DEF_LOCKS);
  const before = rc("Клиенты Сетевики", "00002")[2];
  const after = V2.rowCalc.get("Клиенты Сетевики|00002")![2];
  assert.ok(Math.abs(after.ez - before.ez - 27000) < EPS); // −12000 → +15000: сдвиг +27 000
  assert.ok(Math.abs(after.pn - before.pn - 27000) < EPS);
  // последняя правка ключа — действующая
  const found = correctionValue(withDraft, "Клиенты Сетевики", "00002", "2026-12");
  assert.equal(found?.value, 15000);
});

test("пример владельца: ⟲ База 46 681,06 + запуск +5 000 = Перенос 51 681,06 (итог-абсолют)", () => {
  const base = V.groups.get("00001")![1].ost; // остаток заявки Бриллиантов за ноя (⟲)
  assert.ok(base != null && Math.abs(base - 46681.06) < EPS);
  const draft = buildTransferDraft(base!, 5000);
  assert.ok(draft != null);
  assert.ok(Math.abs(draft.mass - 51681.06) < EPS);
  assert.equal(draft.comp, `База 46\u00A0681,06 + запуск +5\u00A0000,00`);
  // итог-абсолют X → X+1: в X −, в X+1 +; ПВ(X) сдвигается на −итог
  const withEd: ManualInputs = {
    corrections: [...MANUAL.corrections],
    transfers: [
      ...MANUAL.transfers,
      { group: "00001", from: "2026-11", to: "2026-12", mass: draft.mass, comp: draft.comp, isDraft: true },
    ],
  };
  const Ved = computeAll(SCREEN, withEd, DEF_LOCKS);
  assert.ok(Math.abs(transferCell("00001", "2026-11", withEd.transfers) + 51681.06) < EPS);
  assert.ok(Math.abs(transferCell("00001", "2026-12", withEd.transfers) - 51681.06) < EPS);
  assert.ok(
    Math.abs(Ved.groups.get("00001")![1].pv - (V.groups.get("00001")![1].pv - 51681.06)) < EPS,
  );
});

test("быстрый путь: печать числа = итог (база 0); итог 0 — масса 0, не null (038/П.7)", () => {
  const quick = buildTransferDraft(0, 51000);
  assert.ok(quick.mass === 51000);
  const withQuick: ManualInputs = {
    corrections: [...MANUAL.corrections],
    transfers: [
      ...MANUAL.transfers,
      { group: "00002", from: "2026-12", to: "2027-01", mass: quick.mass, isDraft: true },
    ],
  };
  // Массовка дек: исходящий t2 −40 000 замещается итогом −51 000
  assert.equal(transferCell("00002", "2026-12", withQuick.transfers), r2(-40000 - 51000));
  // 038/П.7 (Р.3, вариант Б): итог РОВНО 0 легален — масса 0 это сигнал снять
  // черновик (applyTransferClear, drafts.ts), а не строка переноса: состав
  // строится как прежде; в пачку 0 не уходит (saveflow.ts — страховка)
  const zero = buildTransferDraft(46681.06, -46681.06);
  assert.deepEqual(zero, { mass: 0, comp: `База 46\u00A0681,06 + запуск \u221246\u00A0681,06` });
  assert.deepEqual(buildTransferDraft(0, 0), { mass: 0, comp: `База 0,00 + запуск +0,00` });
  assert.equal(buildTransferDraft(0.1, -0.1).mass, 0); // float-шум суммы гасится r2
  assert.equal(buildTransferDraft(0, 0) == null, false);
});

test("033/П.6: перенос со знаком — минус = обратный перенос X+1 → X, ПВ в обе стороны", () => {
  // Черновик минуса жив: редактор «База 46 681,06 ± запуск −500 000» = −453 318,94
  const draft = buildTransferDraft(46681.06, -500000);
  assert.ok(draft != null && Math.abs(draft.mass + 453318.94) < EPS);
  assert.equal(draft.comp, `База 46\u00A0681,06 + запуск \u2212500\u00A0000,00`);

  // Клетки переворачиваются: from(X) = ноя получает −mass = +453 318,94;
  // to(X+1) = дек — mass = −453 318,94 (transferCell: to +M, from −M)
  const withNeg: ManualInputs = {
    corrections: [...MANUAL.corrections],
    transfers: [
      ...MANUAL.transfers,
      { group: "00001", from: "2026-11", to: "2026-12", mass: draft.mass, isDraft: true },
    ],
  };
  assert.equal(transferCell("00001", "2026-11", withNeg.transfers), -draft.mass);
  assert.equal(transferCell("00001", "2026-12", withNeg.transfers), draft.mass);

  // ПВ пересчитывается в обе стороны: ноя +453 318,94, дек −453 318,94
  const Vneg = computeAll(SCREEN, withNeg, DEF_LOCKS, "2026-12");
  const g01 = (v: ReturnType<typeof computeAll>) => v.groups.get("00001")!;
  assert.ok(Math.abs(g01(Vneg)[1].pv - g01(V)[1].pv + draft.mass) < EPS);
  assert.ok(Math.abs(g01(Vneg)[2].pv - g01(V)[2].pv - draft.mass) < EPS);

  // Тождество: −M из X в X+1 ≡ +M из X+1 в X (обратная пара, масса без знака)
  const reversed: ManualInputs = {
    corrections: [...MANUAL.corrections],
    transfers: [
      ...MANUAL.transfers,
      { group: "00001", from: "2026-12", to: "2026-11", mass: -draft.mass, isDraft: true },
    ],
  };
  const Vrev = computeAll(SCREEN, reversed, DEF_LOCKS, "2026-12");
  assert.equal(transferCell("00001", "2026-11", reversed.transfers), -draft.mass);
  assert.equal(transferCell("00001", "2026-12", reversed.transfers), draft.mass);
  assert.ok(Math.abs(g01(Vrev)[1].pv - g01(Vneg)[1].pv) < EPS);
  assert.ok(Math.abs(g01(Vrev)[2].pv - g01(Vneg)[2].pv) < EPS);
});

test("стр. 2 (В7/П.6): «Оперативный ФП» = плановый выпуск живого расчёта; ИТОГО — золото", () => {
  // Опер = pv живого расчёта — то же число, что Итого «Выпуска по группам»;
  // независимый пересчёт слагаемых на дек (отнесение остатков = дек, В2/В10)
  const exp: Record<string, number> = {
    "00001": r2(2400 - 24 + 46681.06), // zmb + остатки отнесения + ez 0 + tr 0
    "00002": r2(26000 - 260 + 0 + -19000 + -40000),
    "00005": r2(27000 - 270 + 5000 + 25500 + 85000),
    "00006": r2(5000 - 50 + 0 + 4000),
  };
  for (const gInput of FIXTURE_GROUPS) {
    assert.ok(Math.abs(V.groups.get(gInput.group)![2].pv - exp[gInput.group]) < EPS, `pv ${gInput.group}`);
    // янв: год 2027 отсутствует — god NULL («—»), Изм от Года на янв не считается
    assert.equal(V.groups.get(gInput.group)![3].god, null);
  }
  // ИТОГО — только золото: Σ gold pv ≠ Σ all (серебро не входит, как в Итого Выпуска)
  const totGold = GOLD.reduce((a, gn) => a + V.groups.get(gn)![2].pv, 0);
  const totAll = GROUPS_ALL.reduce((a, gn) => a + V.groups.get(gn)![2].pv, 0);
  assert.ok(Math.abs(totGold - 158027.06) < EPS);
  assert.ok(Math.abs(totAll - 166977.06) < EPS);
  assert.ok(Math.abs(totAll - totGold - 8950) < EPS); // ровно pv серебра
});

test("стр. 2 (026 + 028/П.8): план базисной версии = «Итого»-строка базиса, НЕ Σ ПП строк", () => {
  // Цепи, дек: «Итого»-строка базиса (план ВЫПУСКА) = 42000 — отдельный индекс
  // модели (bp), НЕ Σ план-прошлых строк группы (30000 + 10000 = 40000 — план
  // ЗАКАЗОВ по направлениям; смешение разрезов, живой кейс 07.12: группа 00001 —
  // 16334.16 − 15831.98 = 502.18 при Σ направлений 20267.95).
  const bpGroups = FIXTURE_GROUPS.map((gi) =>
    gi.group === "00005"
      ? { ...gi, months: { ...gi.months, "2026-12": { ...gi.months["2026-12"]!, bp: 42000 } } }
      : gi,
  );
  const C = computeAll({ ...SCREEN, groups: bpGroups }, MANUAL, DEF_LOCKS, "2026-12"); // отнесение = дек, как V
  const g5 = C.groups.get("00005")!;
  assert.equal(g5[2].bp, 42000);
  assert.notEqual(g5[2].bp, 40000, "Σ ПП строк — старая формула 026 (возврат был бы незаметен)");
  // «Изм от» при базисе = Оперативный − план базисной версии: pv(дек) 142230 − 42000
  assert.ok(Math.abs(r2(g5[2].pv - (g5[2].bp ?? 0)) - 100230) < EPS);
  // NULL-семантика: месяца без «Итого»-строки — bp null («—»), не 0 и не Σ ПП
  // строк группы (строки не читаются вовсе: план заказов ≠ план выпуска).
  assert.equal(g5[0].bp, null);
  assert.equal(g5[1].bp, null);
  assert.equal(g5[3].bp, null);
  // Фикстура без bp вовсе — все месяцы «—» (раньше дек давал бы Σ ПП = 40000).
  const g0 = V.groups.get("00005")!;
  for (const cell of g0) assert.equal(cell.bp, null);
});

test("kgC: компактный кг-формат (целое без дроби, иначе 1–2 знака, ±)", () => {
  assert.equal(kgC(5000), "+5кг");
  assert.equal(kgC(-6000), "−6кг");
  assert.equal(kgC(85000), "+85кг");
  assert.equal(kgC(5500), "+5,5кг");
  assert.equal(kgC(-12500), "−12,5кг");
  assert.equal(kgC(5250), "+5,25кг");
  assert.equal(kgC(12345), "+12,35кг");
});

test("тултипы «Изм от дата»: заявки по направлениям и переносы, только с комментарием (и7)", () => {
  const tipG = cmpTipData(MANUAL, "00002", GOLD, "2026-12");
  assert.equal(tipG.claims.length, 1);
  assert.equal(tipG.claims[0].dir, "Клиенты Сетевики");
  assert.equal(tipG.claims[0].sum, -12000);
  assert.equal(tipG.transfers.length, 1);
  assert.equal(tipG.transfers[0].sign, -1);
  assert.equal(tipG.transfers[0].mass, 40000);

  const tipI = cmpTipData(MANUAL, null, GOLD, "2026-12");
  assert.equal(tipI.claims.length, 1);
  assert.equal(tipI.claims[0].dir, "Клиенты Сетевики");
  assert.equal(tipI.transfers.length, 2); // приход t1 +85 000, исход t2 −40 000 (золото)
  assert.ok(tipI.transfers.some((t) => t.sign === 1 && t.mass === 85000));
  assert.ok(tipI.transfers.some((t) => t.sign === -1 && t.mass === 40000));

  const tipNov = cmpTipData(MANUAL, "00005", GOLD, "2026-11");
  assert.equal(tipNov.transfers.length, 1);
  assert.equal(tipNov.transfers[0].sign, -1);
  assert.equal(tipNov.transfers[0].mass, 85000);

  const noBasis: ManualInputs = {
    corrections: [{ direction: "Розница", group: "00005", month: "2026-12", value: 999, basis: "" }],
    transfers: [{ group: "00005", from: "2026-12", to: "2027-01", mass: 999, basis: "  " }],
  };
  const tipNone = cmpTipData(noBasis, "00005", GOLD, "2026-12");
  assert.equal(tipNone.claims.length, 0);
  assert.equal(tipNone.transfers.length, 0);
});

test("градуировка панели балансов Q3: ≥2 % красный, ≥0,5 % янтарный, иначе нейтральный", () => {
  const mk = (b1: number, b2: number, d1: number, d2: number) => ({
    month: "x",
    b1,
    b2,
    d1,
    d2,
    div: r2(d1 - d2),
  });
  assert.equal(balSignal(mk(100, 100, 10, 5)).cls, "red"); // 5/100 = 5 %
  assert.equal(balSignal(mk(1000, 1000, 10, 0)).cls, "amb"); // 10/1000 = 1 %
  assert.equal(balSignal(mk(1000, 1000, 1, 0)).cls, "neu"); // 0,1 %
  assert.equal(balSignal({ month: "x", b1: 0, b2: 0, d1: null, d2: null, div: null }).label, "—");
});

test("pvChange: «Изм ПВ» — ПВ_тек − «Итого»-строки базиса за пересечение (033/REQ-5)", () => {
  // Вне пересечения (2026-10) не входит; bp в 2027-01 нет — 0.
  const per = [
    { ost: null, ostTotal: null, ostIn: 0, zap: null, brak: 0, brakFact: null, brakForecast: null, pv: 10, zmb: 0, tr: 0 },
    { ost: null, ostTotal: null, ostIn: 0, zap: null, brak: 0, brakFact: null, brakForecast: null, pv: 40, zmb: 0, tr: 0 },
    { ost: null, ostTotal: null, ostIn: 0, zap: null, brak: 0, brakFact: null, brakForecast: null, pv: 55, zmb: 0, tr: 0 },
  ];
  const months = ["2026-10", "2026-11", "2026-12"];
  const basis = new Map([["2026-11", 25], ["2026-12", 45]]);
  const basisMonths = new Set(["2026-11", "2026-12"]);
  // (40 − 25) + (55 − 45) = 25; октябрь (вне пересечения) не входит.
  assert.equal(pvChange(per, basis, months, basisMonths), 25);
  // Отрицательная дельта — честное число (цвет на экране): 95 − 200.
  assert.equal(pvChange(per, new Map([["2026-11", 100], ["2026-12", 100]]), months, basisMonths), -105);
  // Строки группы нет — минус bp.
  assert.equal(pvChange(undefined, basis, months, basisMonths), -70);
  // Пересечения нет (базис не выбран / строк нет) — null («—»), не 0.
  assert.equal(pvChange(per, basis, months, new Set()), null);
  // Месяц в пересечении, но bp нет (нет «Итого»-строки) — 0: (40−0)+(55−45).
  assert.equal(pvChange(per, new Map([["2026-12", 45]]), months, basisMonths), 50);
});

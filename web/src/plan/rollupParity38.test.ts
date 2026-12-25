// 038/REQ-1…REQ-4: сервер-паритет блока «Выпуск» на sanitized-снимке «Сетей»
// (числа живой приёмки 033 §E). Общая фикстура
// tests/golden/screen_release_038_seti_fixture.json читается здесь (node --test)
// и серверным tests/test_planning_formulas_038.py (pytest): одна и та же
// величина — два порта. Эталон посчитан серверным formulas.py.
//
// Что проверяется:
//   * REQ-1 (П.1) — разрез пар «направление × группа»: pv/pn строк групп;
//   * REQ-2 (П.2) — итог направления только по золоту, серебро — справочно;
//     Σ золотых пар = итогу направления;
//   * REQ-4 (П.4) — Δ на снимке: Δзак в окне без декабря та же, что в полном
//     (воспроизведение — серверные числа фикстуры, каноническое окно).
// Бриф: docs/task-specs/038-acceptance-wave.task-spec.md (Р.1, Р.2, Р.4-К3).

import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import {
  computeAll,
  directionTotals,
  pairKey,
  pairOrders,
  pairOutput,
  r2,
  type DirGroupInput,
  type ManualInputs,
  type OrdersRowInput,
  type ScreenInput,
  type Vitrine,
} from "./formulas.ts";

const FIXTURE_URL = new URL("../../../tests/golden/screen_release_038_seti_fixture.json", import.meta.url);

type Pair = [pv: string, pn: string];
interface Side {
  rows: Array<{ group: string; months: Record<string, Record<string, string | undefined>> }>;
  dir_groups: Array<{ group: string; months: Record<string, Record<string, string | undefined>> }>;
  corrections: Array<{ group: string; month: string; value: string }>;
}
interface SideTotals {
  gold: Pair;
  silver: Pair;
  all: Pair;
  pairs: Record<string, Pair>;
}

const fixture = JSON.parse(readFileSync(fileURLToPath(FIXTURE_URL), "utf-8")) as {
  direction: string;
  as_of_month: string;
  scrap_rates: Record<string, string>;
  gold: string[];
  silver: string[];
  windows: Record<string, { months: string[]; basis_months: string[] }>;
  screen: Side;
  expected: {
    screen: Record<string, SideTotals>;
    repro: Record<string, SideTotals>;
    delta: Record<string, Record<"gold" | "silver" | "all", Pair>>;
  };
};

function screenInput(side: Side, months: string[]): ScreenInput {
  const direction = fixture.direction;
  const rows: OrdersRowInput[] = side.rows.map((row) => ({
    direction,
    group: row.group,
    nesogl: null,
    months: Object.fromEntries(
      Object.entries(row.months).map(([month, per]) => [
        month,
        {
          planPrev: per.plan_prev == null ? null : Number(per.plan_prev),
          zayaUtv: per.zaya_utv == null ? null : Number(per.zaya_utv),
          zayaUtvD: null,
          ost: per.ost == null ? null : Number(per.ost),
        },
      ]),
    ),
  }));
  const dirGroups: DirGroupInput[] = side.dir_groups.map((row) => ({
    direction,
    group: row.group,
    months: Object.fromEntries(
      Object.entries(row.months).map(([month, per]) => [
        month,
        { zap: per.zap == null ? null : Number(per.zap), brak: per.brak == null ? null : Number(per.brak) },
      ]),
    ),
  }));
  return {
    months,
    rows,
    groups: [],
    dirGroups,
    scrapRates: Object.fromEntries(Object.entries(fixture.scrap_rates).map(([k, v]) => [k, Number(v)])),
    asOfMonth: fixture.as_of_month,
    gold: fixture.gold,
  };
}

function manual(side: Side): ManualInputs {
  return {
    corrections: side.corrections.map((c) => ({
      direction: fixture.direction,
      group: c.group,
      month: c.month,
      value: Number(c.value),
    })),
    transfers: [],
  };
}

function vitrineOf(key: "A" | "B"): { vitrine: Vitrine; months: string[]; basisMonths: Set<string> } {
  const window = fixture.windows[key];
  const vitrine = computeAll(
    screenInput(fixture.screen, window.months),
    manual(fixture.screen),
    window.months.map((m) => m > fixture.as_of_month),
    null,
  );
  return { vitrine, months: window.months, basisMonths: new Set(window.basis_months) };
}

function assertPair(actual: number[], expected: Pair, what: string): void {
  assert.equal(r2(actual[0]), Number(expected[0]), what);
  assert.equal(r2(actual[1]), Number(expected[1]), what);
}

function totals(v: Vitrine, groups: string[], months: string[], basisMonths: Set<string>): [number, number] {
  const t = directionTotals(v, new Set(groups), fixture.direction, months, basisMonths);
  return [t.rv ?? 0, t.pn];
}

function pairOf(v: Vitrine, group: string, months: string[], basisMonths: Set<string>): [number, number] {
  const k = pairKey(fixture.direction, group);
  return [pairOutput(v.pairCalc.get(k), months, basisMonths) ?? 0, pairOrders(v.rowCalc.get(k), months, basisMonths)];
}

test("038 §E: текущая сторона «Сетей» — пары, золото, серебро (паритет с сервером, окна A и B)", () => {
  for (const key of ["A", "B"] as const) {
    const { vitrine, months, basisMonths } = vitrineOf(key);
    const expected = fixture.expected.screen[key];
    // REQ-2: итог направления — только золото; серебро — справочно.
    const gold = totals(vitrine, fixture.gold, months, basisMonths);
    assertPair(gold, expected.gold, `итог золота ${key}`);
    const silver = totals(vitrine, fixture.silver, months, basisMonths);
    assertPair(silver, expected.silver, `итог серебра ${key}`);
    // REQ-1: строки групп — pv/pn пары; Σ золотых пар = итогу направления.
    for (const group of [...fixture.gold, ...fixture.silver]) {
      assertPair(pairOf(vitrine, group, months, basisMonths), expected.pairs[group], `пара ${group} ${key}`);
    }
    let sumRv = 0;
    let sumPn = 0;
    for (const group of fixture.gold) {
      const [rv, pn] = pairOf(vitrine, group, months, basisMonths);
      sumRv += rv;
      sumPn += pn;
    }
    assert.equal(r2(sumRv), gold[0], `Σ золотых пар = итог «Расч. выпуск» ${key}`);
    assert.equal(r2(sumPn), gold[1], `Σ золотых пар = итог Σ ПланНовый ${key}`);
  }
});

test("038 §E: Δ «Сетей» — экран минус серверное воспроизведение; Δзак в окне B без декабря та же (П.4)", () => {
  for (const key of ["A", "B"] as const) {
    const { vitrine, months, basisMonths } = vitrineOf(key);
    const parts = [
      ["gold", fixture.gold],
      ["silver", fixture.silver],
      ["all", [...fixture.gold, ...fixture.silver]],
    ] as const;
    for (const [name, groups] of parts) {
      const left = totals(vitrine, [...groups], months, basisMonths);
      const right = fixture.expected.repro[key][name];
      const [dv, dz] = fixture.expected.delta[key][name];
      assert.equal(r2(left[0] - Number(right[0])), Number(dv), `Δвып ${name} ${key}`);
      assert.equal(r2(left[1] - Number(right[1])), Number(dz), `Δзак ${name} ${key}`);
    }
  }
  // Инвариант к началу окна (П.4): Δзак одинакова в A и B.
  for (const name of ["gold", "silver", "all"] as const) {
    assert.deepEqual(
      fixture.expected.delta.B[name][1],
      fixture.expected.delta.A[name][1],
      `Δзак ${name}: окно B ≠ окну A`,
    );
  }
  assert.deepEqual(fixture.expected.delta.A.all, ["3486.81", "298.84"]);
  assert.deepEqual(fixture.expected.delta.A.gold, ["3387.97", "200.00"]);
});

test("038 §E: числа живой приёмки — Σ ПланНовый 204 741,30; «Расч. выпуск» 212 587,09", () => {
  // «Расч. выпуск» 212 673,37 из §E — по старой формуле брака («будущий = 0»);
  // с П.3 вычитается факт брака января 86,28.
  assert.deepEqual(fixture.expected.screen.A.all, ["212587.09", "204741.30"]);
  assert.deepEqual(fixture.expected.screen.A.gold, ["212587.09", "204642.46"]);
  assert.deepEqual(fixture.expected.screen.A.silver, ["0.00", "98.84"]);
  assert.deepEqual(fixture.expected.repro.A.gold, ["209199.12", "204442.46"]);
});

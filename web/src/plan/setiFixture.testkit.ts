// Тестовый доступ к общей фикстуре «Сетей» (038; числа живой приёмки 033 §E):
// tests/golden/screen_release_038_seti_fixture.json. Её читают серверный
// tests/test_planning_formulas_038.py и фронтовые тесты (node --test). Файл —
// не тест и не входит в сборку приложения (импортируется только из *.test.ts).

import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import type { ManualInputs, OrdersRowInput, ScreenInput, Vitrine } from "./formulas.ts";
import { computeAll, type DirGroupInput } from "./formulas.ts";

const FIXTURE_URL = new URL("../../../tests/golden/screen_release_038_seti_fixture.json", import.meta.url);

export type Pair = [first: string, second: string];
export interface SideTotals {
  gold: Pair;
  silver: Pair;
  all: Pair;
  pairs: Record<string, Pair>;
}
export interface SetiSide {
  rows: Array<{ group: string; months: Record<string, Record<string, string | undefined>> }>;
  dir_groups: Array<{ group: string; months: Record<string, Record<string, string | undefined>> }>;
  corrections: Array<{ group: string; month: string; value: string }>;
}
export interface SetiFixture {
  direction: string;
  as_of_month: string;
  scrap_rates: Record<string, string>;
  gold: string[];
  silver: string[];
  groups: Array<{ code: string; name: string; metal: string }>;
  windows: Record<string, { months: string[]; basis_months: string[] }>;
  screen: SetiSide;
  expected: {
    screen: Record<string, SideTotals>;
    repro: Record<string, SideTotals>;
    delta: Record<string, Record<"gold" | "silver" | "all", Pair>>;
  };
}

export function loadSetiFixture(): SetiFixture {
  return JSON.parse(readFileSync(fileURLToPath(FIXTURE_URL), "utf-8")) as SetiFixture;
}

export function setiRows(side: SetiSide, direction: string, zayaUtvDOf: (group: string) => string | null = () => null): OrdersRowInput[] {
  return side.rows.map((row) => ({
    direction,
    group: row.group,
    nesogl: null,
    months: Object.fromEntries(
      Object.entries(row.months).map(([month, per]) => [
        month,
        {
          planPrev: per.plan_prev == null ? null : Number(per.plan_prev),
          zayaUtv: per.zaya_utv == null ? null : Number(per.zaya_utv),
          zayaUtvD: zayaUtvDOf(row.group) == null ? null : Number(zayaUtvDOf(row.group)),
          ost: per.ost == null ? null : Number(per.ost),
        },
      ]),
    ),
  }));
}

export function setiInput(side: SetiSide, direction: string, months: string[], gold: string[], asOfMonth: string, scrap: Record<string, string>): ScreenInput {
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
    rows: setiRows(side, direction),
    groups: [],
    dirGroups,
    scrapRates: Object.fromEntries(Object.entries(scrap).map(([k, v]) => [k, Number(v)])),
    asOfMonth,
    gold,
  };
}

export function setiManual(side: SetiSide, direction: string): ManualInputs {
  return {
    corrections: side.corrections.map((c) => ({ direction, group: c.group, month: c.month, value: Number(c.value) })),
    transfers: [],
  };
}

/** Витрина текущей стороны «Сетей» на окне A («дек.26–мар.27») или B («с янв.27»). */
export function setiVitrine(fixture: SetiFixture, key: "A" | "B"): { vitrine: Vitrine; months: string[]; basisMonths: Set<string> } {
  const window = fixture.windows[key];
  const vitrine = computeAll(
    setiInput(fixture.screen, fixture.direction, window.months, fixture.gold, fixture.as_of_month, fixture.scrap_rates),
    setiManual(fixture.screen, fixture.direction),
    window.months.map((m) => m > fixture.as_of_month),
    null,
  );
  return { vitrine, months: window.months, basisMonths: new Set(window.basis_months) };
}

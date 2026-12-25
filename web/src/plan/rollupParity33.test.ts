// 033/REQ-1+REQ-4: сервер-паритет направленческого разреза и рабочего значения
// брака. Общая фикстура tests/golden/screen_rollup_033_fixture.json (числа —
// ручной расчёт) читается здесь (node --test) и серверным
// tests/test_planning_formulas_033.py (pytest): одна свёртка — два порта.
//
// Ветви REQ-4 (закрытый/as_of/будущий) покрыты напрямую (workingBrak) и свёрткой
// (brak в группах, ПВ по рабочему значению); REQ-1 — dirCalc витрины и
// «Расчётный выпуск» за пересечение (releaseOutput).

import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import {
  computeAll,
  releaseOrders,
  releaseOutput,
  r2,
  workingBrak,
  type DirGroupInput,
  type ManualInputs,
  type ScreenInput,
} from "./formulas.ts";

const FIXTURE_033_URL = new URL("../../../tests/golden/screen_rollup_033_fixture.json", import.meta.url);
const fixture33 = JSON.parse(readFileSync(fileURLToPath(FIXTURE_033_URL), "utf-8")) as {
  months: string[];
  locks: boolean[];
  ost_assign: string | null;
  as_of_month: string;
  scrap_rates: Record<string, string>;
  basis_months: string[];
  rows: Array<{
    direction: string;
    group: string;
    months: Record<string, Record<string, string | undefined>>;
  }>;
  groups: Array<{
    group: string;
    months: Record<string, Record<string, string | undefined>>;
  }>;
  dir_groups: Array<{
    direction: string;
    group: string;
    months: Record<string, Record<string, string | undefined>>;
  }>;
  transfers: Array<{ group: string; from: string; to: string; mass: string }>;
  expected: {
    groups: Array<{
      group: string;
      months: Array<{
        ez: string;
        pn: string;
        pv: string;
        brak: string;
        brak_fact: string | null;
        brak_forecast: string | null;
        ost_in: string;
        ost_total: string | null;
        tr: string;
      }>;
    }>;
    dir_calc: Array<{
      direction: string;
      months: Array<{
        zap: string | null;
        brak: string;
        brak_fact: string | null;
        brak_forecast: string | null;
        ost: string | null;
        ez: string;
      }>;
    }>;
    release: Array<{ direction: string; value: string }>;
    release_orders: Array<{ direction: string; value: string }>;
  };
};

/** Стороны фикстуры 033 → вход computeAll (паритет с _operands_033 сервера). */
function screenInput33(): ScreenInput {
  return {
    months: fixture33.months,
    rows: fixture33.rows.map((row) => ({
      direction: row.direction,
      group: row.group,
      months: Object.fromEntries(
        Object.entries(row.months).map(([month, per]) => [
          month,
          {
            planPrev: per.plan_prev != null ? Number(per.plan_prev) : null,
            zayaUtv: per.zaya_utv != null ? Number(per.zaya_utv) : null,
            zayaUtvD: null,
            ost: per.ost != null ? Number(per.ost) : null,
          },
        ]),
      ),
    })),
    groups: fixture33.groups.map((item) => ({
      group: item.group,
      months: Object.fromEntries(
        Object.entries(item.months).map(([month, per]) => [
          month,
          {
            zap: per.zap != null ? Number(per.zap) : null,
            brak: per.brak != null ? Number(per.brak) : null,
            god: null,
          },
        ]),
      ),
    })),
    dirGroups: fixture33.dir_groups.map((item): DirGroupInput => ({
      direction: item.direction,
      group: item.group,
      months: Object.fromEntries(
        Object.entries(item.months).map(([month, per]) => [
          month,
          {
            zap: per.zap != null ? Number(per.zap) : null,
            brak: per.brak != null ? Number(per.brak) : null,
          },
        ]),
      ),
    })),
    scrapRates: Object.fromEntries(
      Object.entries(fixture33.scrap_rates).map(([code, rate]) => [code, Number(rate)]),
    ),
    asOfMonth: fixture33.as_of_month,
  };
}

test("workingBrak: закрытый = факт, всякий незакрытый = max(факт, Запуск × %) (038/REQ-3)", () => {
  const asOf = "2026-12-01";
  // Закрытый: факт (null = 0), прогноза нет.
  assert.deepEqual(workingBrak("2026-11-01", null, null, 0.1, asOf), { brak: 0, forecast: null });
  assert.deepEqual(workingBrak("2026-11-01", 60, 1, 0.1, asOf), { brak: 1, forecast: null });
  // Месяц as_of: max(факт, фактЗапуск × %); прогноз больше — берётся прогноз.
  assert.deepEqual(workingBrak("2026-12-01", 50, 2, 0.1, asOf), { brak: 5, forecast: 5 });
  // Факт больше — рабочее = факт.
  assert.deepEqual(workingBrak("2026-12-01", 10, 6, 0.1, asOf), { brak: 6, forecast: 1 });
  // Ставки нет (0%): прогноз 0, рабочее = факт.
  assert.deepEqual(workingBrak("2026-12-01", 40, 1, 0, asOf), { brak: 1, forecast: 0 });
  // Запуска нет: прогноза нет; факт решает.
  assert.deepEqual(workingBrak("2026-12-01", null, 3, 0.1, asOf), { brak: 3, forecast: null });
  // Будущий — то же правило, что месяц as_of (038/П.3; «будущие = 0» отменено):
  // 99 × 10% = 9,90 > факт 9 → рабочее 9,90, прогноз показывается.
  assert.deepEqual(workingBrak("2027-01-01", 99, 9, 0.1, asOf), { brak: 9.9, forecast: 9.9 });
  // Будущий, факт больше прогноза: рабочее = факт, прогноз — в тултипе.
  assert.deepEqual(workingBrak("2027-02-01", 50, 9, 0.1, asOf), { brak: 9, forecast: 5 });
  // Будущий, ставки нет (запись справочника отсутствует = 0%): факт.
  assert.deepEqual(workingBrak("2027-03-01", 99, 7, 0, asOf), { brak: 7, forecast: 0 });
  // Будущий без запуска и без факта: 0, прогноза нет.
  assert.deepEqual(workingBrak("2027-04-01", null, null, 0.1, asOf), { brak: 0, forecast: null });
  // Слепка нет (null): всё «закрыто» → факт (консервативно).
  assert.deepEqual(workingBrak("2027-01-01", 99, 9, 0.1, null), { brak: 9, forecast: null });
});

test("workingBrak: округление прогноза = серверу, без двойного округления (review 033 к.2, must_fix)", () => {
  // Произведение «запуск (3 зн.) × доля (4 зн.)» имеет до 7 знаков и аддитивным
  // не является: r2 через масштаб 1e-3 округлял вверх в окне x.xx45…x.xx4999,
  // сервер (formulas.py r2 = одиночное floor(x·100 + 0.5)) — вниз: экран ≠
  // запись на 0.01 г. Эталон — tests/test_planning_formulas_033.py (тот же
  // набор пар) и общая фикстура 033 (пары «ТестОкр1»/«ТестОкр2» в dir_calc).
  const asOf = "2026-12-01";
  const pairs: Array<[zap: number, rate: number, expected: number]> = [
    [1.249, 0.1, 0.12], // фронтовый r2 давал 0.13
    [12.349, 0.1, 1.23], // фронтовый r2 давал 1.24
    [200, 0.15, 30], // круглая пара (замер verify к.1/к.2)
    [30, 0.1, 3],
    [100, 0.1235, 12.35], // ставка 4 знака, половинка — вверх
    [1000.001, 0.03, 30], // 3-й–5-й знаки произведения отбрасываются
  ];
  for (const [zap, rate, expected] of pairs) {
    const w = workingBrak(asOf, zap, 0, rate, asOf);
    assert.equal(w.forecast, expected, `forecast zap=${zap} rate=${rate}`);
    assert.equal(w.brak, expected, `brak zap=${zap} rate=${rate}`);
  }
  // Запуска нет (null) — прогноза нет (038/П.3: без фактЗапуска показывать нечего).
  assert.deepEqual(workingBrak(asOf, null, 0, 0.1, asOf), { brak: 0, forecast: null });
  // Будущий месяц — та же арифметика одиночного округления (038/П.3).
  const future = "2027-01-01";
  assert.deepEqual(workingBrak(future, 1.249, 0, 0.1, asOf), { brak: 0.12, forecast: 0.12 });
  assert.deepEqual(workingBrak(future, 100, 3, 0.1235, asOf), { brak: 12.35, forecast: 12.35 });
});

test("computeAll: группы — ПВ по рабочему браку, состав тултипа (033/REQ-4)", () => {
  const vitrine = computeAll(screenInput33(), manualInputs33(), fixture33.locks, fixture33.ost_assign);
  for (const expected of fixture33.expected.groups) {
    const per = vitrine.groups.get(expected.group);
    assert.ok(per != null, `нет группы ${expected.group}`);
    assert.equal(per.length, expected.months.length);
    per.forEach((calc, i) => {
      const exp = expected.months[i];
      assert.equal(r2(calc.pv), Number(exp.pv), `pv ${expected.group}/${i}`);
      assert.equal(r2(calc.brak), Number(exp.brak), `brak ${expected.group}/${i}`);
      assert.equal(
        calc.brakFact == null ? null : r2(calc.brakFact),
        exp.brak_fact == null ? null : Number(exp.brak_fact),
        `brakFact ${expected.group}/${i}`,
      );
      assert.equal(
        calc.brakForecast == null ? null : r2(calc.brakForecast),
        exp.brak_forecast == null ? null : Number(exp.brak_forecast),
        `brakForecast ${expected.group}/${i}`,
      );
      assert.equal(r2(calc.ostIn), Number(exp.ost_in), `ostIn ${expected.group}/${i}`);
      assert.equal(r2(calc.tr), Number(exp.tr), `tr ${expected.group}/${i}`);
    });
  }
});

test("computeAll: направленческий разрез dirCalc (033/REQ-1, паритет с сервером)", () => {
  const vitrine = computeAll(screenInput33(), manualInputs33(), fixture33.locks, fixture33.ost_assign);
  for (const expected of fixture33.expected.dir_calc) {
    const per = vitrine.dirCalc.get(expected.direction);
    assert.ok(per != null, `нет направления ${expected.direction}`);
    assert.equal(per.length, expected.months.length);
    per.forEach((calc, i) => {
      const exp = expected.months[i];
      assert.equal(calc.zap == null ? null : r2(calc.zap), exp.zap == null ? null : Number(exp.zap), `zap ${expected.direction}/${i}`);
      assert.equal(r2(calc.brak), Number(exp.brak), `brak ${expected.direction}/${i}`);
      assert.equal(
        calc.brakFact == null ? null : r2(calc.brakFact),
        exp.brak_fact == null ? null : Number(exp.brak_fact),
        `brakFact ${expected.direction}/${i}`,
      );
      assert.equal(
        calc.brakForecast == null ? null : r2(calc.brakForecast),
        exp.brak_forecast == null ? null : Number(exp.brak_forecast),
        `brakForecast ${expected.direction}/${i}`,
      );
      assert.equal(calc.ost == null ? null : r2(calc.ost), exp.ost == null ? null : Number(exp.ost), `ost ${expected.direction}/${i}`);
      assert.equal(r2(calc.ez), Number(exp.ez), `ez ${expected.direction}/${i}`);
    });
  }
  // Состав направлений — пары dirGroups ∪ строки заказов (направление только
  // со строками заказов — тоже в разрезе, без zap/brak).
  assert.deepEqual(
    [...vitrine.dirCalc.keys()],
    fixture33.expected.dir_calc.map((d) => d.direction),
  );
});

test("releaseOutput: «Расчётный выпуск» за пересечение, БЕЗ переносов (033/REQ-1)", () => {
  const vitrine = computeAll(screenInput33(), manualInputs33(), fixture33.locks, fixture33.ost_assign);
  const basisMonths = new Set<string>(fixture33.basis_months);
  for (const expected of fixture33.expected.release) {
    const v = releaseOutput(vitrine.dirCalc.get(expected.direction), fixture33.months, basisMonths);
    assert.equal(r2(v ?? NaN), Number(expected.value), expected.direction);
  }
  // Пересечения нет (базиса нет) — null («—»), не 0.
  assert.equal(releaseOutput(vitrine.dirCalc.get("ВЭД"), fixture33.months, new Set()), null);
  // Направления в dirCalc нет (нет ни пар, ни строк) — 0 при непустом базисе:
  // суммы нет, «—» только про отсутствие пересечения.
  assert.equal(releaseOutput(undefined, fixture33.months, basisMonths), 0);
});

test("releaseOrders: Σ ПланНовый строк направления за пересечение (033/REQ-2, паритет с сервером)", () => {
  const vitrine = computeAll(screenInput33(), manualInputs33(), fixture33.locks, fixture33.ost_assign);
  const basisMonths = new Set<string>(fixture33.basis_months);
  for (const expected of fixture33.expected.release_orders) {
    const v = releaseOrders(vitrine.rowCalc, expected.direction, fixture33.months, basisMonths);
    assert.equal(r2(v), Number(expected.value), expected.direction);
  }
  // Чужое направление (строк нет) — 0: суммы нет, «—» только про
  // отсутствие пересечения (воспроизведение блока не собирается).
  assert.equal(releaseOrders(vitrine.rowCalc, "НетТакого", fixture33.months, basisMonths), 0);
  // Пустой rowCalc — 0 (сумма по пустому фильтру).
  assert.equal(releaseOrders(new Map(), "ВЭД", fixture33.months, basisMonths), 0);
});

function manualInputs33(): ManualInputs {
  return {
    corrections: [],
    transfers: fixture33.transfers.map((item) => ({
      group: item.group,
      from: item.from,
      to: item.to,
      mass: Number(item.mass),
    })),
  };
}

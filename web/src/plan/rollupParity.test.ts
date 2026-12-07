// Паритет фронтового предпросмотра с серверной свёрткой (REQ-8, окно 027):
// запись версии из экрана считает итог СЕРВЕРОМ, но записанное обязано совпадать
// с предпросмотром витрины (computeAll). Обе стороны — порт одной формулы ФД §4,
// и расхождение портов ловится только ОБЩЕЙ фикстурой: один и тот же набор
// операндов + одни и те же ожидания читают этот тест (node --test) и серверный
// tests/test_planning_formulas_golden.py (pytest). Эталон —
// tests/golden/screen_rollup_fixture.json (числа — ручной расчёт мира
// test_plan_versions.world).
//
// Фикстура хранит массы строками (масштаб — часть контракта мер); здесь они
// читаются Number(...): значения фикстуры квантованы до 2 знаков и точны в
// float64, свёртка сравнивается через r2.

import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { computeAll, r2, type ManualInputs, type ScreenInput } from "./formulas.ts";

const R2_PROBES_URL = new URL("../../../tests/golden/r2_half_probes.json", import.meta.url);
const FIXTURE_URL = new URL("../../../tests/golden/screen_rollup_fixture.json", import.meta.url);
const fixture = JSON.parse(readFileSync(fileURLToPath(FIXTURE_URL), "utf-8")) as {
  months: string[];
  locks: boolean[];
  ost_assign: string | null;
  rows: Array<{
    direction: string;
    group: string;
    months: Record<string, Record<string, string | undefined>>;
  }>;
  groups: Array<{
    group: string;
    months: Record<string, Record<string, string | undefined>>;
  }>;
  corrections: Array<{ direction: string; group: string; month: string; value: string }>;
  transfers: Array<{ group: string; from: string; to: string; mass: string }>;
  expected: {
    rows: Array<{ direction: string; group: string; months: Array<{ ez: string; pn: string }> }>;
    groups: Array<{ group: string; months: Array<{ ez: string; pn: string; pv: string }> }>;
    balances: Array<{
      month: string;
      b1: string;
      b2: string;
      d1: string | null;
      d2: string | null;
      div: string | null;
    }>;
  };
};

/** Стороны фикстуры → вход computeAll: NULL-операнд = «—», не 0. */
function screenInput(): ScreenInput {
  return {
    months: fixture.months,
    rows: fixture.rows.map((row) => ({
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
    groups: fixture.groups.map((item) => ({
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
  };
}

function manualInputs(): ManualInputs {
  return {
    corrections: fixture.corrections.map((item) => ({
      direction: item.direction,
      group: item.group,
      month: item.month,
      value: Number(item.value),
    })),
    transfers: fixture.transfers.map((item) => ({
      group: item.group,
      from: item.from,
      to: item.to,
      mass: Number(item.mass),
    })),
  };
}

test("computeAll совпадает с общей фикстурой паритета (строки заказов)", () => {
  const vitrine = computeAll(screenInput(), manualInputs(), fixture.locks, fixture.ost_assign);
  for (const expected of fixture.expected.rows) {
    const per = vitrine.rowCalc.get(`${expected.direction}|${expected.group}`);
    assert.ok(per != null, `нет строки ${expected.direction}|${expected.group}`);
    assert.equal(per.length, expected.months.length);
    per.forEach((calc, i) => {
      assert.equal(r2(calc.ez), Number(expected.months[i].ez), `ez ${expected.direction}/${i}`);
      assert.equal(r2(calc.pn), Number(expected.months[i].pn), `pn ${expected.direction}/${i}`);
    });
  }
});

test("computeAll совпадает с общей фикстурой паритета (группы: ЕщеЗаяв/ПланНовый/Плановый выпуск)", () => {
  const vitrine = computeAll(screenInput(), manualInputs(), fixture.locks, fixture.ost_assign);
  for (const expected of fixture.expected.groups) {
    const per = vitrine.groups.get(expected.group);
    assert.ok(per != null, `нет группы ${expected.group}`);
    assert.equal(per.length, expected.months.length);
    per.forEach((calc, i) => {
      const exp = expected.months[i];
      assert.equal(r2(calc.ez), Number(exp.ez), `ez ${expected.group}/${i}`);
      assert.equal(r2(calc.pn), Number(exp.pn), `pn ${expected.group}/${i}`);
      assert.equal(r2(calc.pv), Number(exp.pv), `pv ${expected.group}/${i}`);
    });
  }
});

test("computeAll совпадает с общей фикстурой паритета (балансы и Δ)", () => {
  const vitrine = computeAll(screenInput(), manualInputs(), fixture.locks, fixture.ost_assign);
  const bal = vitrine.bal;
  assert.equal(bal.length, fixture.expected.balances.length);
  bal.forEach((calc, i) => {
    const exp = fixture.expected.balances[i];
    assert.equal(calc.month, exp.month);
    assert.equal(r2(calc.b1), Number(exp.b1), `b1 ${exp.month}`);
    assert.equal(r2(calc.b2), Number(exp.b2), `b2 ${exp.month}`);
    // Первый месяц окна: Δ нет («—», null), не ноль («совпало») — NULL ≠ 0.
    if (exp.d1 == null) {
      assert.equal(calc.d1, null);
      assert.equal(calc.d2, null);
      assert.equal(calc.div, null);
    } else {
      assert.equal(r2(calc.d1 ?? NaN), Number(exp.d1), `d1 ${exp.month}`);
      assert.equal(r2(calc.d2 ?? NaN), Number(exp.d2), `d2 ${exp.month}`);
      assert.equal(r2(calc.div ?? NaN), Number(exp.div), `div ${exp.month}`);
    }
  });
});

// 030/П.7 (backlog 230): пробы половинок x.xx5 — все 10 обязаны совпадать с
// сервером (exact-Decimal half-up); фронт повторяет математику без float-шума.
test("r2: 10 проб половинок (backlog 230) — half-up как сервер", () => {
  const probes = JSON.parse(readFileSync(fileURLToPath(R2_PROBES_URL), "utf-8")).probes as Array<{
    mass: string;
    expected: string;
  }>;
  assert.equal(probes.length, 10, "в фикстуре обязано быть 10 проб");
  for (const p of probes) {
    assert.equal(r2(Number(p.mass)), Number(p.expected), `r2(${p.mass})`);
  }
});

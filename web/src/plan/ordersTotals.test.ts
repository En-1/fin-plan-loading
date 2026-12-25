// 038/П.1, П.2: общая чистая функция сумм строк и блока «Выпуск» — её зовут
// экран (OrdersTable) и Excel (exportExcel): «Excel — те же числа» по построению.
// Числа — sanitized-снимок «Сетей» (§E, tests/golden/screen_release_038_seti_fixture.json).

import assert from "node:assert/strict";
import test from "node:test";

import {
  buildOrdersLines,
  directionRelease,
  hasPodRows,
  pairRelease,
  readRepro,
  rowsTotals,
  silverRelease,
  totalRelease,
  type OrdersLine,
  type ReproIndex,
  type Sums,
} from "./ordersTotals.ts";
import type { ReleasePlanSnapshot } from "../api.ts";
import type { ScreenModel } from "./model.ts";
import { loadSetiFixture, setiRows, setiVitrine, type SetiFixture } from "./setiFixture.testkit.ts";

const fixture: SetiFixture = loadSetiFixture();
const DIR = fixture.direction;

/** Воспроизведение базиса фикстуры в том виде, в каком его отдал сервер. */
function reproOf(key: "A" | "B"): ReproIndex {
  const r = fixture.expected.repro[key];
  const directions = new Map<string, Sums>([[DIR, { rv: Number(r.gold[0]), pn: Number(r.gold[1]) }]]);
  const pairs = new Map<string, Sums>();
  for (const [group, [pv, pn]] of Object.entries(r.pairs)) {
    pairs.set(`${DIR}|${group}`, { rv: Number(pv), pn: Number(pn) });
  }
  return { size: directions.size, directions, pairs };
}

const cents = (value: number): number => Math.round(value * 100) / 100;

test("038 §E: блок «Выпуск» итога направления — только золото; Δ как на экране (окна A и B)", () => {
  for (const key of ["A", "B"] as const) {
    const { vitrine, months, basisMonths } = setiVitrine(fixture, key);
    const repro = reproOf(key);
    const cell = directionRelease(vitrine, DIR, months, basisMonths, repro);
    const [dv, dz] = fixture.expected.delta[key].gold;
    assert.equal(cell.rv, Number(fixture.expected.screen[key].gold[0]), `rv ${key}`);
    assert.equal(cell.dv, Number(dv), `Δвып ${key}`);
    assert.equal(cell.dz, Number(dz), `Δзак ${key}`);
    // «в т.ч. серебро» — справочно: та же формула по серебряным парам.
    const silver = silverRelease(vitrine, DIR, months, basisMonths, repro);
    const [sdv, sdz] = fixture.expected.delta[key].silver;
    assert.equal(silver.rv, Number(fixture.expected.screen[key].silver[0]));
    assert.equal(silver.dv, Number(sdv), `Δвып серебра ${key}`);
    assert.equal(silver.dz, Number(sdz), `Δзак серебра ${key}`);
    // В снимке одно направление: ИТОГО = итог направления, серебро под ИТОГО = серебру направления.
    assert.deepEqual(totalRelease(vitrine, months, basisMonths, repro), cell);
    assert.deepEqual(silverRelease(vitrine, null, months, basisMonths, repro), silver);
  }
});

test("038 §E: строка группы — «Расч. выпуск» и Δ своей пары (направление × группа)", () => {
  const { vitrine, months, basisMonths } = setiVitrine(fixture, "A");
  const repro = reproOf("A");
  const pairs = fixture.expected.screen.A.pairs;
  const reproPairs = fixture.expected.repro.A.pairs;
  for (const group of [...fixture.gold, ...fixture.silver]) {
    const cell = pairRelease(vitrine, DIR, group, months, basisMonths, repro);
    assert.equal(cell.rv, Number(pairs[group][0]), `rv пары ${group}`);
    assert.equal(cell.dv, cents(Number(pairs[group][0]) - Number(reproPairs[group][0])), `Δвып пары ${group}`);
    assert.equal(cell.dz, cents(Number(pairs[group][1]) - Number(reproPairs[group][1])), `Δзак пары ${group}`);
  }
  // Серебро 00006: выпуска нет, Δ = корректировка +98,84; группа без корректировок — Δзак 0.
  assert.deepEqual(pairRelease(vitrine, DIR, "00006", months, basisMonths, repro), { rv: 0, dv: 98.84, dz: 98.84 });
  assert.equal(pairRelease(vitrine, DIR, "00003", months, basisMonths, repro).dz, 0);
  // Σ «Расч. выпуск» золотых строк = итогу направления (П.1, до сотой).
  let sum = 0;
  for (const group of fixture.gold) sum += pairRelease(vitrine, DIR, group, months, basisMonths, repro).rv ?? 0;
  assert.equal(cents(sum), directionRelease(vitrine, DIR, months, basisMonths, repro).rv);
});

test("038: без воспроизведения базиса Δ пусты (как «Изм от» без базиса); пара вне разреза базиса — 0", () => {
  const { vitrine, months, basisMonths } = setiVitrine(fixture, "A");
  const none: ReproIndex = { size: 0, directions: new Map(), pairs: new Map() };
  const cell = directionRelease(vitrine, DIR, months, basisMonths, none);
  assert.equal(cell.rv, Number(fixture.expected.screen.A.gold[0]));
  assert.equal(cell.dv, null);
  assert.equal(cell.dz, null);
  assert.deepEqual(totalRelease(vitrine, months, basisMonths, none), cell);
  assert.deepEqual(silverRelease(vitrine, DIR, months, basisMonths, none), { rv: 0, dv: null, dz: null });
  // Блок есть, но пары группы в разрезе базиса нет: базис = 0, Δ = текущая сторона.
  const sparse: ReproIndex = { size: 1, directions: new Map([[DIR, { rv: 1, pn: 1 }]]), pairs: new Map() };
  const pair = pairRelease(vitrine, DIR, "00005", months, basisMonths, sparse);
  assert.equal(pair.dv, pair.rv);
  assert.equal(pair.dz, Number(fixture.expected.screen.A.pairs["00005"][1]));
  // Пересечения нет — «Расч. выпуск» и Δ пусты.
  assert.deepEqual(directionRelease(vitrine, DIR, months, new Set(), reproOf("A")), { rv: null, dv: null, dz: null });
});

test("038: readRepro — снимок → индекс направлений (имя витрины) и пар", () => {
  const snapshot = {
    basis_repro: [{ direction_code: "Сети", pv: "209199.12", pn: "204442.46" }],
    basis_repro_pairs: [
      { direction_code: "Сети", analytic_group_code: "00005", pv: "79140.83", pn: "73150.17" },
    ],
  } as unknown as ReleasePlanSnapshot;
  const repro = readRepro(snapshot);
  assert.equal(repro.size, 1);
  assert.deepEqual(repro.directions.get("Клиенты Сетевики"), { rv: 209199.12, pn: 204442.46 });
  assert.deepEqual(repro.pairs.get("Клиенты Сетевики|00005"), { rv: 79140.83, pn: 73150.17 });
  assert.equal(readRepro({ basis_repro: null, basis_repro_pairs: null } as unknown as ReleasePlanSnapshot).size, 0);
});

test("038/П.2: четыре комбинации «Подряд / Серебро» — итог направления и ИТОГО только по золоту", () => {
  const { vitrine, months } = setiVitrine(fixture, "A");
  const shown = months.map((_m, i) => i);
  const openShown = [1, 2, 3];
  // ЗаяУтвД у одной золотой строки — фильтру «Подряд» есть что показать.
  const allRows = setiRows(fixture.screen, DIR, (group) => (group === "00002" ? "150.000" : null));
  const metal = new Map(fixture.groups.map((g) => [g.code, g.metal]));
  const model = { dirOrder: [DIR], input: { rows: allRows }, groupMetal: metal } as unknown as Pick<
    ScreenModel,
    "dirOrder" | "input" | "groupMetal"
  >;
  assert.equal(hasPodRows(allRows, months), true);
  assert.equal(hasPodRows(setiRows(fixture.screen, DIR), months), false);

  const goldRows = allRows.filter((r) => metal.get(r.group) === "Золото");
  const silverRows = allRows.filter((r) => metal.get(r.group) === "Серебро");
  const gold = rowsTotals(vitrine, goldRows, months, shown, openShown);
  const silver = rowsTotals(vitrine, silverRows, months, shown, openShown);
  const every = rowsTotals(vitrine, allRows, months, shown, openShown);
  // Σ ПланНовый золотых строк = итогу направления «Сетей» по золоту (204 642,46).
  assert.equal(cents(gold.pn.reduce((a, b) => a + b, 0)), 204642.46);
  assert.equal(cents(silver.pn.reduce((a, b) => a + b, 0)), 98.84);
  // Итог + «в т.ч. серебро» = Σ всех строк (до сотой) — по всем полям.
  for (const field of ["pp", "zu", "ez", "pn"] as const) {
    assert.deepEqual(
      gold[field].map((v, i) => cents(v + silver[field][i])),
      every[field].map(cents),
      field,
    );
  }

  for (const pod of [false, true]) {
    for (const showSilver of [false, true]) {
      const what = `под=${pod} серебро=${showSilver}`;
      const lines = buildOrdersLines(model, months, { pod, silver: showSilver });
      const head = lines.find((line): line is Extract<OrdersLine, { kind: "dirhead" }> => line.kind === "dirhead");
      const itogo = lines.find((line): line is Extract<OrdersLine, { kind: "itogo" }> => line.kind === "itogo");
      if (!head || !itogo) throw new Error(`нет строки заголовка/ИТОГО: ${what}`);
      // Итог направления и ИТОГО — золотые строки при любом фильтре.
      assert.deepEqual(head.rows.map((r) => r.group), goldRows.map((r) => r.group), what);
      assert.deepEqual(rowsTotals(vitrine, head.rows, months, shown, openShown), gold, what);
      assert.deepEqual(rowsTotals(vitrine, itogo.rows, months, shown, openShown), gold, what);
      const sub = lines.filter((line) => line.kind === "subsum");
      const groups = lines.filter((line) => line.kind === "group");
      assert.equal(groups.filter((g) => g.kind === "group" && !g.isSilver).length, goldRows.length, what);
      assert.equal(lines.filter((line) => line.kind === "davalka").length, pod ? 1 : 0, what);
      if (showSilver) {
        // Серебро — своими строками и справочной строкой под ними и под ИТОГО.
        assert.equal(groups.filter((g) => g.kind === "group" && g.isSilver).length, silverRows.length, what);
        assert.deepEqual(
          sub.map((line) => line.kind === "subsum" && line.direction),
          [DIR, null],
          what,
        );
        for (const line of sub) {
          if (line.kind !== "subsum") continue;
          assert.deepEqual(rowsTotals(vitrine, line.rows, months, shown, openShown), silver, what);
        }
      } else {
        assert.equal(sub.length, 0, what);
        assert.equal(groups.filter((g) => g.kind === "group" && g.isSilver).length, 0, what);
      }
    }
  }
});

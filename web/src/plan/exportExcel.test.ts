// Тесты экспорта «⤓ Excel» (П.3 часть 5, REQ-6; чек-лист I.17): книга exceljs
// собирается в памяти — состав листов, подпись среза в шапке, значения клеток
// (граммы/2 знака ЧИСЛОВЫМ форматом), лист «Правки» (строка, месяц, старое →
// новое, основание), имя файла, детерминизм повторной генерации. node:test,
// чистая логика без DOM (паттерн формул/черновиков): фикстура снимка →
// buildScreenModel/computeVitrine → buildPlanWorkbook.

import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import type { FactItem, PlanRowItem, ReleasePlanSnapshot } from "../api.ts";
import { buildScreenModel, computeVitrine } from "./model.ts";
import { fmt } from "./formulas.ts";
import {
  cancelSavedTransfer,
  putCorrectionDraft,
  putTransferDraft,
  EMPTY_DRAFTS,
  type Drafts,
} from "./drafts.ts";
import { buildPlanWorkbook, planExportFilename, writePlanBuffer, type PlanExportInput } from "./exportExcel.ts";
import type { Worksheet } from "exceljs";

// ─── Фикстура: окно окт.26–янв.27, срез 15.12.2026 (окт/ноя закрыты) ──────────

const MONTHS = ["2026-10-01", "2026-11-01", "2026-12-01", "2027-01-01"];
const LOCKS = [false, false, true, true];

// 030/П.8: общий сценарий ГФП-фолбэка с сервером — pytest читает тот же файл.
const GFP_SCENARIO_URL = new URL("../../../tests/golden/gfp_fallback_scenario.json", import.meta.url);

function snapshotFixture(): ReleasePlanSnapshot {
  const f = (
    direction: string,
    group: string,
    period: string,
    source_code: string,
    mass_g: string,
  ): FactItem => ({ direction, analytic_group_code: group, period, source_code, mass_g });
  return {
    snapshot: {
      capture_id: 42,
      as_of: "2026-12-15T09:40:00",
      row_count: 15,
      grain: "direction|group|period|source",
    },
    captures: [],
    window: MONTHS,
    basis: {
      selected: {
        load_batch_id: 101,
        loaded_at: "2026-11-20T10:00:00",
        param_year: 2026,
        param_plan_kind: "оперативный",
        as_of: "2026-11-05",
        source_file: "fp-op.xlsx",
        capture_id: 42,
      },
      versions: [],
    },
    annual_batches: [],
    directions: [
      { channel: "ВЭД", name: "Клиенты ВЭД" },
      { channel: "Розница", name: "Розница" },
    ],
    groups: [
      { code: "00001", name: "Бриллианты", metal: "Золото" },
      { code: "00005", name: "Цепи", metal: "Золото" },
      { code: "00006", name: "Серебро", metal: "Серебро" },
      // скрытые группы (В4): в слепке есть, экран/экспорт/ИТОГО их не показывают
      { code: "00000", name: "Прочее", metal: "Золото" },
      { code: "00008", name: "_Комплектующие", metal: "Золото" },
      { code: "00009", name: "Услуги", metal: "Золото" },
    ],
    // 033/REQ-3: справочник «% брака» обязателен в снимке (review к.1); здесь — пуст
    scrap_rates: {},
    facts: [
      f("Клиенты ВЭД", "00001", "2026-12-01", "ЗаяУтв", "30000"),
      f("Клиенты ВЭД", "00001", "2027-01-01", "ЗаяУтв", "20000"),
      f("Клиенты ВЭД", "00001", "2026-12-01", "ЗаяНеСогл", "1500"),
      f("Клиенты ВЭД", "00001", "2026-11-01", "Остатки", "500"),
      f("Клиенты ВЭД", "00001", "2026-12-01", "ЗаяУтвД", "7000"),
      f("Клиенты ВЭД", "00005", "2026-12-01", "ЗаяУтв", "10000"),
      f("Клиенты ВЭД", "00005", "2026-11-01", "Остатки", "300"),
      f("Клиенты ВЭД", "00006", "2026-12-01", "ЗаяУтв", "8000"),
      f("Розница", "00001", "2026-12-01", "ЗаяУтв", "5000"),
      f("Розница", "00001", "2026-12-01", "ФактПлан", "40000"),
      f("Розница", "00001", "2026-12-01", "ФактБрак", "1000"),
      f("Розница", "00001", "2027-01-01", "ФактПлан", "35000"),
      f("Розница", "00001", "2027-01-01", "ФактБрак", "500"),
      f("Розница", "00005", "2026-12-01", "ФактПлан", "12000"),
      f("Розница", "00006", "2026-12-01", "ФактПлан", "9000"),
      // факты скрытых групп (В4): не должны нигде проявиться
      f("Клиенты ВЭД", "00000", "2026-12-01", "ЗаяУтв", "7777"),
      f("Клиенты ВЭД", "00008", "2026-11-01", "Остатки", "9999"),
      f("Розница", "00009", "2026-12-01", "ФактПлан", "5555"),
    ],
    declared_current: [
      { batch_id: 71, direction_code: "ВЭД", analytic_group_code: "00001", period: "2026-12-01", mass_g: "1000" },
    ],
    transfers: [
      {
        batch_id: 72,
        direction_code: "ВЭД",
        analytic_group_code: "00005",
        period: "2027-01-01",
        request_period: "2026-12-01",
        mass_g: "2000",
      },
      {
        batch_id: 70,
        direction_code: "ВЭД",
        analytic_group_code: "00001",
        period: "2026-12-01",
        request_period: "2026-11-01",
        mass_g: "1500",
      },
    ],
    basis_plan: [
      { direction_code: "ВЭД", analytic_group_code: "00001", period: "2026-12-01", mass_g: "46681.06" },
      { direction_code: "ВЭД", analytic_group_code: "00001", period: "2027-01-01", mass_g: "30000" },
      { direction_code: "ВЭД", analytic_group_code: "00005", period: "2026-12-01", mass_g: "15000" },
      { direction_code: "Розница", analytic_group_code: "00001", period: "2026-12-01", mass_g: "6000" },
      // 028/П.8: «Итого»-строки базиса — план ВЫПУСКА (основа «Изм от»);
      // значения = Σ ПП строк тех же групп фикстуры, чтобы числа теста
      // остались прежними — меняется ИСТОЧНИК (индекс, не Σ строк).
      { direction_code: "Итого", analytic_group_code: "00001", period: "2026-12-01", mass_g: "52681.06" },
      { direction_code: "Итого", analytic_group_code: "00005", period: "2026-12-01", mass_g: "15000" },
    ],
    // 033/REQ-7е: блок воспроизведения базиса (Δвып/Δзак) — значения выбраны
    // читаемыми дельтами: ВЭД pv 27000/pn 90000, Розница pv 90000/pn 60000.
    basis_repro: [
      { direction_code: "ВЭД", pv: "27000", pn: "90000" },
      { direction_code: "Розница", pv: "90000", pn: "60000" },
    ],
    annual_plan: [
      { direction_code: "Розница", analytic_group_code: "00001", period: "2026-12-01", mass_g: "50000" },
      { direction_code: "Розница", analytic_group_code: "00001", period: "2027-01-01", mass_g: "45000" },
      { direction_code: "Розница", analytic_group_code: "00005", period: "2026-12-01", mass_g: "14000" },
    ],
  };
}

/** Черновики всех трёх видов: корректировка, перенос (перекрывает сохранённый), откат. */
function draftsFixture(): Drafts {
  const withCancel = cancelSavedTransfer(
    EMPTY_DRAFTS,
    "00001",
    "2026-11-01",
    "2026-12-01",
    "откат по решению",
  );
  const withCorr = putCorrectionDraft(withCancel, {
    direction: "Клиенты ВЭД",
    group: "00001",
    month: "2027-01-01",
    value: 5000,
    basis: "факт заявок январь",
  });
  return putTransferDraft(withCorr, {
    group: "00005",
    from: "2026-12-01",
    to: "2027-01-01",
    mass: 2500,
    base: 0,
    delta: 2500,
    comp: "",
    basis: "перенос цепей",
  });
}

function buildInput(overrides?: Partial<PlanExportInput>, snapshot: ReleasePlanSnapshot = snapshotFixture()): PlanExportInput {
  const model = buildScreenModel(snapshot);
  const drafts = draftsFixture();
  // В2/В10: месяц отнесения = дек.26 (первый открытый при LOCKS); вся сумма
  // остатков входит в плановый выпуск только этого месяца.
  const vitrine = computeVitrine(model, drafts, LOCKS, MONTHS[2]);
  return {
    model,
    vitrine,
    drafts,
    selected: [1, 2, 3], // показано ноя.26 (закрыт) + дек/янв (открытые)
    locks: LOCKS,
    ostAssign: 2,
    filters: { pod: true, silver: true },
    basisLabel: "v101",
    now: new Date(2026, 11, 16, 17, 15),
    ...overrides,
  };
}

// ─── Хелперы поиска строк ─────────────────────────────────────────────────────

function findRow(ws: Worksheet, text: string, col: number): number {
  for (let r = 1; r <= ws.rowCount; r++) {
    if (ws.getCell(r, col).value === text) return r;
  }
  return -1;
}

function findRow2(ws: Worksheet, colA: string, colB: string): number {
  for (let r = 1; r <= ws.rowCount; r++) {
    if (ws.getCell(r, 1).value === colA && ws.getCell(r, 2).value === colB) return r;
  }
  return -1;
}

// ─── Тесты ────────────────────────────────────────────────────────────────────

test("книга: 4 листа — Заказы, Выпуск, Правки, Сравнение итогов", async () => {
  const wb = await buildPlanWorkbook(buildInput());
  assert.deepEqual(
    wb.worksheets.map((w) => w.name),
    ["Заказы", "Выпуск", "Правки", "Сравнение итогов"],
  );
});

test("подпись среза в шапке каждого листа: слепок, базис, окно, дата выгрузки", async () => {
  const wb = await buildPlanWorkbook(buildInput());
  for (const ws of wb.worksheets) {
    const s = ws.getCell("A1").value;
    assert.equal(typeof s, "string", `лист ${ws.name}: A1 — строка`);
    assert.ok(
      String(s).includes("слепок #42 от 15.12.26 09:40"),
      `лист ${ws.name}: слепок — ${s}`,
    );
    assert.ok(String(s).includes("базис v101"), `лист ${ws.name}: базис — ${s}`);
    assert.ok(
      String(s).includes("окно окт.26–янв.27 (4 мес., показано: ноя.26, дек.26, янв.27)"),
      `лист ${ws.name}: окно — ${s}`,
    );
    assert.ok(
      String(s).includes("выгрузка 16.12.2026 17:15"),
      `лист ${ws.name}: дата выгрузки — ${s}`,
    );
  }
});

test("Заказы: массы — числа с форматом «граммы, 2 знака» (не текст); NULL — 0", async () => {
  const ws = (await buildPlanWorkbook(buildInput())).getWorksheet("Заказы")!;
  const r = findRow2(ws, "Клиенты ВЭД", "Бриллианты");
  assert.ok(r > 0, "строка группы ВЭД × Бриллианты");
  // План новый дек = ЗаяУтв 30000 + ЕщеЗаяв 17681.06 (M0+M1 влитие + КМ 1000)
  const pn = ws.getCell(r, 20);
  assert.equal(typeof pn.value, "number", "План новый — число, не текст");
  assert.equal(pn.value, 47681.06);
  assert.equal(pn.numFmt, "#,##0.00");
  // Коррект ручная: черновик поверх сохранённого (янв 5000, дек 1000)
  assert.equal(ws.getCell(r, 15).value, 5000);
  assert.equal(ws.getCell(r, 14).value, 1000);
  assert.equal(ws.getCell(r, 15).numFmt, "#,##0"); // В5/П.9: корректировка — вывод 0 знаков
  // 031/П.8: NULL в файле — ЧИСЛО 0 (колонки суммируются); на экране «—» —
  // путь экрана fmt формул (правило NULL ≠ 0 экрана не меняется).
  const rr = findRow2(ws, "Розница", "Бриллианты");
  assert.ok(rr > 0);
  assert.equal(ws.getCell(rr, 10).value, 0);
  assert.equal(fmt(null), "—", "экран: NULL остаётся «—»");
  assert.equal(ws.getCell(rr, 7).numFmt, "#,##0.00", "NULL-ячейка — числовой формат");
});

test("Заказы: колонки «Коррект ручная» — только открытые ПОКАЗАННЫЕ месяцы", async () => {
  const ws = (await buildPlanWorkbook(buildInput())).getWorksheet("Заказы")!;
  // 7 служебных (4 + Расч. выпуск + Δвып + Δзак) + pp/zu/ez/pn × 3 мес + km × 2 (ноя.26 закрыт — km нет)
  assert.equal(ws.columnCount, 21);
  assert.equal(ws.getCell(2, 14).value, "Коррект ручная");
  assert.deepEqual([ws.getCell(3, 14).value, ws.getCell(3, 15).value], ["дек.26", "янв.27"]);
});

// 033/REQ-7е («что видно — то выгружается»): колонки направления за пересечение
// {дек.26, янв.27} (basis_plan фикстуры). rv = (ΣЗапуск − ΣБрак) + Остатки +
// ΣЕщеЗаяв: ВЭД — запуска нет, только ЕщеЗаяв строк (дек 14681.06 = 17681.06 +
// 5000 − 8000 перезаказ серебра, янв 15000); Розница — (61000 − 1000) + 1000
// (дек) + 35000 (янв). Дельты — от basis_repro (ВЭД pv 27000/pn 90000):
// Δвып 2681.06, Δзак = Σ ПН строк 97681.06 − 90000.
test("Заказы: «Расч. выпуск»/«Δвып»/«Δзак» — итог направления за пересечение (REQ-1/REQ-2)", async () => {
  const ws = (await buildPlanWorkbook(buildInput())).getWorksheet("Заказы")!;
  assert.equal(ws.getCell(2, 5).value, "Расч. выпуск (за пересечение)");
  assert.equal(ws.getCell(2, 6).value, "Δвып (за пересечение)");
  assert.equal(ws.getCell(2, 7).value, "Δзак (за пересечение)");
  const headVe = findRow(ws, "Клиенты ВЭД", 1);
  assert.ok(headVe > 0, "строка заголовка ВЭД");
  assert.equal(ws.getCell(headVe, 5).value, 29681.06);
  assert.equal(ws.getCell(headVe, 5).numFmt, "#,##0.00");
  assert.equal(ws.getCell(headVe, 6).value, 2681.06);
  assert.equal(ws.getCell(headVe, 7).value, 7681.06);
  const headRr = findRow(ws, "Розница", 1);
  assert.ok(headRr > 0);
  // 038/П.3: брак будущего месяца = max(факт, Запуск × %) — факт января 500
  // (прежде «будущий = 0» его отбрасывал): 40 000 − 1 000 + 35 000 − 500.
  assert.equal(ws.getCell(headRr, 5).value, 95500);
  assert.equal(ws.getCell(headRr, 6).value, 5500);
  assert.equal(ws.getCell(headRr, 7).value, -54000); // отрицательная дельта — число, не текст
  assert.equal(ws.getCell(headRr, 7).numFmt, "#,##0.00");
  // Строки групп: rv/Δ — итог НАПРАВЛЕНИЯ («—» на экране, 0 в файле, 031/П.8)
  const g = findRow2(ws, "Клиенты ВЭД", "Бриллианты");
  assert.ok(g > 0);
  assert.equal(ws.getCell(g, 5).value, 0);
  assert.equal(ws.getCell(g, 6).value, 0);
  assert.equal(ws.getCell(g, 7).value, 0);
});

test("Заказы: без basis_repro Δвып/Δзак НЕ заполняются (как «Изм от» без базиса)", async () => {
  const snap = snapshotFixture();
  snap.basis_repro = null;
  const ws = (await buildPlanWorkbook(buildInput(undefined, snap))).getWorksheet("Заказы")!;
  const headVe = findRow(ws, "Клиенты ВЭД", 1);
  assert.ok(headVe > 0);
  assert.equal(ws.getCell(headVe, 5).value, 29681.06, "rv остаётся: пересечение есть");
  assert.equal(ws.getCell(headVe, 6).value, null, "Δвып без воспроизведения — пусто");
  assert.equal(ws.getCell(headVe, 7).value, null, "Δзак без воспроизведения — пусто");
});

// 033/REQ-5+REQ-7е: «Изм ПВ» = Σ(ПВ_тек − «Итого»-строки базиса) за пересечение.
// Бриллианты: (58181.06 − 52681.06) + (49500 − 0) = 55000 (038/П.3: брак января
// = факт 500, прежде «будущий = 0»); Цепи: (14800 − 15000) + (2500 − 0) = 2300;
// Серебро: 1000 − 0; Итого (золото): 55000 + 2300.
test("Выпуск: «Изм ПВ» — итог за пересечение по группам и Итого (REQ-5)", async () => {
  const ws = (await buildPlanWorkbook(buildInput())).getWorksheet("Выпуск")!;
  assert.equal(ws.getCell(2, 18).value, "Изм ПВ (за пересечение)");
  const rBr = findRow(ws, "Бриллианты", 1);
  assert.ok(rBr > 0);
  assert.equal(ws.getCell(rBr, 18).value, 55000);
  assert.equal(ws.getCell(rBr, 18).numFmt, "#,##0.00");
  const rCe = findRow(ws, "Цепи", 1);
  assert.ok(rCe > 0);
  assert.equal(ws.getCell(rCe, 18).value, 2300);
  const rAg = findRow(ws, "Серебро", 1);
  assert.ok(rAg > 0);
  assert.equal(ws.getCell(rAg, 18).value, 1000);
  const rIt = findRow(ws, "Итого", 1);
  assert.ok(rIt > 0);
  assert.equal(ws.getCell(rIt, 18).value, 57300); // золото-группы: 55000 + 2300
});

test("Выпуск: без базиса «Изм ПВ» НЕ заполняется (как «Изм от», В11/П.3)", async () => {
  const snap = snapshotFixture();
  snap.basis = { selected: null, versions: [] };
  snap.basis_plan = [];
  snap.basis_repro = null;
  const ws = (await buildPlanWorkbook(buildInput({ basisLabel: "—" }, snap))).getWorksheet("Выпуск")!;
  assert.equal(ws.getCell(2, 18).value, "Изм ПВ (за пересечение)", "колонка на месте");
  const rBr = findRow(ws, "Бриллианты", 1);
  assert.ok(rBr > 0);
  assert.equal(ws.getCell(rBr, 18).value, null, "ячейка не заполняется");
  const rIt = findRow(ws, "Итого", 1);
  assert.ok(rIt > 0);
  assert.equal(ws.getCell(rIt, 18).value, null, "Итого не заполняется");
});

test("Заказы: «что видно — то выгружается» — фильтры строк Подряд/Серебро", async () => {
  const on = (await buildPlanWorkbook(buildInput())).getWorksheet("Заказы")!;
  assert.ok(findRow(on, "Серебро", 2) > 0, "серебро-группа выгружается при фильтре вкл");
  const d = findRow(on, "В тч подряд (Д)", 2);
  assert.ok(d > 0, "строка «В тч подряд» выгружается при фильтре вкл");
  assert.equal(on.getCell(d, 12).value, 7000); // ЗаяУтвД дек
  const off = (
    await buildPlanWorkbook(buildInput({ filters: { pod: false, silver: false } }))
  ).getWorksheet("Заказы")!;
  assert.equal(findRow(off, "Серебро", 2), -1, "фильтр выкл — серебро-строк нет");
  assert.equal(findRow(off, "В тч подряд (Д)", 2), -1, "фильтр выкл — подряд-строк нет");
  // Итог направления серебро включает и при скрытых строках (как на экране)
  const head = findRow(off, "Клиенты ВЭД", 1);
  assert.ok(head > 0);
  assert.equal(off.getCell(head, 20).value, 62681.06);
});

test("Выпуск: плановый выпуск и Итого — числа; перенос со знаком; остатки отнесением", async () => {
  const ws = (await buildPlanWorkbook(buildInput())).getWorksheet("Выпуск")!;
  const rCe = findRow(ws, "Цепи", 1);
  assert.ok(rCe > 0);
  // Перенос дек: черновик 2500 перекрыл сохранённый 2000 — исходящий минус
  assert.equal(ws.getCell(rCe, 13).value, -2500);
  assert.equal(ws.getCell(rCe, 13).numFmt, "#,##0.00");
  const rBr = findRow(ws, "Бриллианты", 1);
  assert.ok(rBr > 0);
  assert.equal(ws.getCell(rBr, 2).value, 500); // Остатки: Σ за весь слепок (В9)
  const pv = ws.getCell(rBr, 16); // ПВ дек = 39000 + Остатки 500 (отнесение) + 18681.06 + 0
  assert.equal(typeof pv.value, "number", "Плановый выпуск — число");
  assert.equal(pv.value, 58181.06);
  assert.equal(pv.numFmt, "#,##0.00");
  const rIt = findRow(ws, "Итого", 1);
  assert.ok(rIt > 0, "строка Итого");
  // П.4/В4: Итого — золото-группы: без серебра (pv Серебра дек = 1000)
  assert.equal(ws.getCell(rIt, 16).value, 72981.06);
});

test("П.2/В2: экспорт — остатки одной суммой и месяц отнесения (как на экране)", async () => {
  const wb = await buildPlanWorkbook(buildInput());
  // Шапки: «Заказы» — Σ за слепок; «Выпуск» — месяц отнесения в заголовке
  const on = wb.getWorksheet("Заказы")!;
  assert.equal(on.getCell(2, 4).value, "Остатки (Σ за слепок)");
  const out = wb.getWorksheet("Выпуск")!;
  assert.equal(out.getCell(2, 2).value, "Остатки (отнесение: дек.26)");
  // Заказы: строка — Σ остатков за весь слепок (500 в ноя), итог направления
  const rBr = findRow2(on, "Клиенты ВЭД", "Бриллианты");
  assert.ok(rBr > 0);
  assert.equal(on.getCell(rBr, 4).value, 500);
  const rRr = findRow2(on, "Розница", "Бриллианты");
  assert.ok(rRr > 0);
  assert.equal(on.getCell(rRr, 4).value, 0); // остатков нет ни в одном месяце (031/П.8: 0)
  const head = findRow(on, "Клиенты ВЭД", 1);
  assert.ok(head > 0);
  assert.equal(on.getCell(head, 4).value, 800); // Σ направления: 500 + 300
  // Выпуск: pv несёт остатки ⇔ месяцу отнесения (дек); янв — без остатков
  const rCe = findRow(out, "Цепи", 1);
  assert.ok(rCe > 0);
  assert.equal(out.getCell(rCe, 2).value, 300); // Σ за слепок
  assert.equal(out.getCell(rCe, 13).value, -2500); // tr дек
  // pv янв = только перенос +2500: сумма остатков 300 НЕ входит молча (В3)
  assert.equal(out.getCell(rCe, 17).value, 2500);
});

test("П.3/В4: группы 00000/_Комплектующие/Услуги скрыты — модель, экспорт, ИТОГО, балансы", async () => {
  const input = buildInput();
  // модель: скрытых нет ни в золоте, ни в серебре, ни в строках заказов
  for (const code of ["00000", "00008", "00009"]) {
    assert.ok(!input.model.goldGroups.includes(code), `${code} не в золоте`);
    assert.ok(!input.model.silverGroups.includes(code), `${code} не в серебре`);
  }
  assert.ok(
    input.model.input.rows.every((r) => !["00000", "00008", "00009"].includes(r.group)),
    "строк скрытых групп нет",
  );
  // витрина: группы не считаются; их массы (ЗаяУтв 7777, ФактПлан 5555) и
  // остатки (9999) не входят ни в pv/ИТОГО, ни в балансы
  assert.equal(input.vitrine.groups.has("00000"), false);
  assert.equal(input.vitrine.groups.has("00008"), false);
  assert.equal(input.vitrine.groups.has("00009"), false);
  assert.equal(input.vitrine.bal[2].b2, 72981.06); // ПВ дек: золото, без скрытых и серебра (П.4)
  // экспорт: строки скрытых групп нет ни на «Заказах», ни на «Выпуске»
  const wb = await buildPlanWorkbook(input);
  for (const ws of [wb.getWorksheet("Заказы")!, wb.getWorksheet("Выпуск")!]) {
    for (const name of ["Прочее", "_Комплектующие", "Услуги"]) {
      for (const col of [1, 2]) {
        assert.equal(findRow(ws, name, col), -1, `лист ${ws.name}, кол. ${col}: ${name} скрыт`);
      }
    }
  }
});

test("П.4/В4: Итого и балансы — золото-группы; серебро видно строкой, в итоги не входит", async () => {
  const input = buildInput();
  const out = (await buildPlanWorkbook(input)).getWorksheet("Выпуск")!;
  // Серебро-группа остаётся видимой строкой (pv дек = 1000)…
  const rAg = findRow(out, "Серебро", 1);
  assert.ok(rAg > 0, "серебро-группа видна строкой");
  assert.equal(out.getCell(rAg, 16).value, 1000);
  // …но в Итого не входит: 58181.06 (Бриллианты) + 14800 (Цепи), без 1000 серебра
  const rIt = findRow(out, "Итого", 1);
  assert.ok(rIt > 0);
  assert.equal(out.getCell(rIt, 16).value, 72981.06);
  // Итого «Остатки» — тоже золото: 500 + 300 (у серебра остатков нет)
  assert.equal(out.getCell(rIt, 2).value, 800);
  // Балансы — те же правила (В4): b2 дек = Итого ПВ золота
  assert.equal(input.vitrine.bal[2].b2, 72981.06);
});

test("П.5/В6: ГФП-фолбэк «План прошлый» — нет базиса → годовой ФП; месяцы без ГФП — пусто", async () => {
  // Живой контур 26.11: basis.selected = null, версий 0, basis_plan пуст —
  // «План прошлый» = annual_plan снимка (В6), с подсветкой происхождения.
  const snap = snapshotFixture();
  snap.basis = { selected: null, versions: [] };
  snap.basis_plan = [];
  const model = buildScreenModel(snap);
  assert.equal(model.ppFromAnnual, true, "фолбэк активен: basis.selected = null");
  // Розница × Бриллианты: ГФП есть на дек/янв, ноября нет → NULL («—», пометка)
  const r = model.input.rows.find((x) => x.direction === "Розница" && x.group === "00001")!;
  assert.ok(r, "строка Розница × Бриллианты");
  assert.equal(r.months["2026-12-01"]?.planPrev, 50000);
  assert.equal(r.months["2027-01-01"]?.planPrev, 45000);
  assert.equal(r.months["2026-11-01"]?.planPrev, null);
  // Строка без ГФП (ВЭД × Бриллианты — в annual_plan её нет) — NULL, не 0
  const v = model.input.rows.find((x) => x.direction === "Клиенты ВЭД" && x.group === "00001")!;
  assert.equal(v.months["2026-12-01"]?.planPrev, null);
  const input = buildInput({ basisLabel: "—" }, snap);
  // Витрина: ЕщеЗаяв(дек) Розница = [ПП(ноя) 0 + ПП(дек) 50000] − [ЗУ(ноя) 0 + ЗУ(дек) 5000] = 45000
  assert.equal(input.vitrine.rowCalc.get("Розница|00001")![2].ez, 45000);
  // Экспорт «что видно — то и выгружается»: подпись несёт происхождение,
  // клетки «План прошлый» — значения ГФП (ноя — «—»)
  const ws = (await buildPlanWorkbook(input)).getWorksheet("Заказы")!;
  assert.ok(
    String(ws.getCell("A1").value).includes("базис — (План прошлый — из годового ФП)"),
    `подпись среза: ${ws.getCell("A1").value}`,
  );
  const rr = findRow2(ws, "Розница", "Бриллианты");
  assert.ok(rr > 0);
  assert.equal(ws.getCell(rr, 8).value, 0); // ПП ноя: нет ГФП (031/П.8: 0 в файле)
  assert.equal(ws.getCell(rr, 9).value, 50000); // ПП дек: из ГФП
  assert.equal(ws.getCell(rr, 10).value, 45000); // ПП янв: из ГФП
  // В8/П.7: базиса нет — «Изм от …» без даты
  const cmp = (await buildPlanWorkbook(input)).getWorksheet("Сравнение итогов")!;
  assert.equal(cmp.getCell(3, 9).value, "Изм от");
  // В11/П.3 (026): без базиса «Изм от» пусто ЦЕЛИКОМ — клетки не заполняются
  // (не «—»: «—» остаётся за NULL-данными ПРИ базисе)
  const rBrNoBasis = findRow(cmp, "Бриллианты", 1);
  assert.ok(rBrNoBasis > 0);
  assert.equal(cmp.getCell(rBrNoBasis, 9).value, null, "Изм от без базиса — пусто");
  const rItNoBasis = findRow(cmp, "ИТОГО", 1);
  assert.equal(cmp.getCell(rItNoBasis, 9).value, null, "ИТОГО Изм от без базиса — пусто");
});


// 030/П.8 (backlog 239, REQ-8): базис выбран, но пуст в окне → «План прошлый» =
// годовой ФП — фронт ПОВТОРЯЕТ СЕРВЕР (screen_version.load_operands: базис без
// строк реальных направлений в окне → молча годовой; записанная версия =
// предпросмотр). Общая фикстура с pytest (tests/golden/gfp_fallback_scenario.json):
// базис 2027-осей вне окна; сентинел «Итого» в окне — не операнд плана заказов.
test("П.8/030: ГФП-фолбэк — базис пуст в окне → годовой, паритет с сервером", () => {
  const scenario = JSON.parse(readFileSync(fileURLToPath(GFP_SCENARIO_URL), "utf-8")) as {
    window: string[];
    basis_rows: PlanRowItem[];
    annual_rows: PlanRowItem[];
    expected_plan_prev: Array<{ period: string; mass_g: string }>;
  };
  const snap = snapshotFixture();
  snap.window = scenario.window;
  // Снимок несёт только строки в окне (серверное _plan_sums: period.in(window)) —
  // 2027-оси базиса в него не попадают; остаётся сентинел «Итого» — базис «пуст».
  snap.basis_plan = scenario.basis_rows.filter((r) => scenario.window.includes(r.period));
  snap.annual_plan = scenario.annual_rows;
  assert.notEqual(snap.basis.selected, null, "базис выбран — фолбэк именно по пустоте в окне");
  const model = buildScreenModel(snap);
  assert.equal(model.ppFromAnnual, true, "базис выбран, но пуст в окне → ГФП (повтор сервера)");
  const row = model.input.rows.find((x) => x.direction === "Клиенты ВЭД" && x.group === "00001")!;
  assert.ok(row, "строка Клиенты ВЭД × Бриллианты");
  for (const e of scenario.expected_plan_prev) {
    assert.equal(row.months[e.period]?.planPrev, Number(e.mass_g), `planPrev ${e.period}`);
  }
});
test("Правки: черновики — строка, месяц, старое → новое, основание", async () => {
  const ws = (await buildPlanWorkbook(buildInput())).getWorksheet("Правки")!;
  assert.deepEqual(
    [1, 2, 3, 4, 5, 6].map((c) => ws.getCell(2, c).value),
    ["Вид", "Строка", "Месяц", "Старое", "Новое", "Основание"],
  );
  // Корректировка: сохранённой на янв нет — старое «—»
  assert.equal(ws.getCell(3, 1).value, "Корректировка");
  assert.equal(ws.getCell(3, 2).value, "Клиенты ВЭД × Бриллианты");
  assert.equal(ws.getCell(3, 3).value, "янв.27");
  assert.equal(ws.getCell(3, 4).value, 0); // 031/П.8: «старое» без сохранённого — 0
  assert.equal(ws.getCell(3, 5).value, 5000);
  assert.equal(ws.getCell(3, 5).numFmt, "#,##0"); // В5/П.9: корректировка — вывод 0 знаков
  assert.equal(ws.getCell(3, 6).value, "факт заявок январь");
  // Перенос: черновик 2500 перекрывает сохранённый 2000
  assert.equal(ws.getCell(4, 1).value, "Перенос");
  assert.equal(ws.getCell(4, 2).value, "Цепи");
  assert.equal(ws.getCell(4, 3).value, "дек.26 → янв.27");
  assert.equal(ws.getCell(4, 4).value, 2000);
  assert.equal(ws.getCell(4, 5).value, 2500);
  assert.equal(ws.getCell(4, 5).numFmt, "#,##0.00"); // перенос — масса, 2 знака (не корректировка)
  assert.equal(ws.getCell(4, 6).value, "перенос цепей");
  // Откат сохранённого переноса (FR-031): 1500 → 0
  assert.equal(ws.getCell(5, 1).value, "Откат переноса");
  assert.equal(ws.getCell(5, 2).value, "Бриллианты");
  assert.equal(ws.getCell(5, 3).value, "ноя.26 → дек.26");
  assert.equal(ws.getCell(5, 4).value, 1500);
  assert.equal(ws.getCell(5, 5).value, 0);
  assert.equal(ws.getCell(5, 6).value, "откат по решению");
});

test("Сравнение итогов: Год ФП / Оперативный / Изм — числа с форматом", async () => {
  const ws = (await buildPlanWorkbook(buildInput())).getWorksheet("Сравнение итогов")!;
  const rBr = findRow(ws, "Бриллианты", 1);
  assert.ok(rBr > 0);
  // П.2 (026): заголовок сокращён до «ОПЕР ФП» (полное имя — в подсказке заголовка экрана)
  assert.equal(ws.getCell(3, 7).value, "ОПЕР ФП");
  assert.equal(ws.getCell(rBr, 6).value, 50000); // Год ФП дек
  // В7/П.6: Оперативный = pv живого расчёта (то же, что Итого «Выпуска по группам»)
  assert.equal(ws.getCell(rBr, 7).value, 58181.06);
  assert.equal(ws.getCell(rBr, 8).value, 8181.06); // Изм от Года = Опер − Год
  const izd = ws.getCell(rBr, 9); // Изм от «05.11» = Оперативный − план базисной версии
  assert.equal(izd.value, 5500); // 58181.06 − «Итого»-строка базиса 00001 (028/П.8; 52681.06 = Σ ПП этой группы — совпадение фикстуры)
  assert.equal(izd.numFmt, "#,##0.00");
  // В8/П.7: дата в заголовке — as_of базисной версии (05.11), не дата слепка (15.12)
  assert.equal(ws.getCell(3, 9).value, "Изм от «05.11»");
  const rIt = findRow(ws, "ИТОГО", 1);
  assert.ok(rIt > 0, "строка ИТОГО (только золото)");
  assert.equal(ws.getCell(rIt, 6).value, 64000);
  // ИТОГО Опер = Итого ПВ золота (72981.06, П.4) — «как в Сравнении Итогов»
  assert.equal(ws.getCell(rIt, 7).value, 72981.06);
  assert.equal(ws.getCell(rIt, 8).value, 8981.06);
  // ИТОГО Изм от = Опер − Σ «Итого»-строк золота (52681.06 + 15000) (028/П.8)
  assert.equal(ws.getCell(rIt, 9).value, 5300);
  assert.ok(findRow(ws, "Серебро", 1) > 0, "серебро-группы после ИТОГО");
});

test("имя файла: fin-plan_plan-vypuska_ГГГГ-ММ-ДД.xlsx", () => {
  assert.equal(
    planExportFilename(new Date(2026, 10, 25, 17, 15)),
    "fin-plan_plan-vypuska_2026-11-25.xlsx",
  );
  assert.equal(
    planExportFilename(new Date(2027, 0, 3, 9, 0)),
    "fin-plan_plan-vypuska_2027-01-03.xlsx",
  );
});

test("детерминизм: повторная генерация того же состояния байт-в-байт", async () => {
  const input = buildInput();
  const b1 = Buffer.from(await writePlanBuffer(await buildPlanWorkbook(input), input.now));
  const b2 = Buffer.from(await writePlanBuffer(await buildPlanWorkbook(input), input.now));
  assert.ok(b1.byteLength > 0);
  assert.equal(Buffer.compare(b1, b2), 0, "повторная генерация совпадает байт-в-байт");
  // exceljs штампует zip-записи моментом генерации (DOS, 2 с) — канонизация
  // меток от `now` держит байты: пауза между генерациями ничего не меняет.
  await new Promise((res) => setTimeout(res, 2100));
  const b3 = Buffer.from(await writePlanBuffer(await buildPlanWorkbook(input), input.now));
  assert.equal(Buffer.compare(b1, b3), 0, "генерация после паузы в 2+ с совпадает байт-в-байт");
});

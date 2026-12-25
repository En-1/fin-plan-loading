// 038/П.1, П.2, П.5 — статические контракты таблицы «Заказы по направлениям»
// (браузерного харнесса у web-набора нет — паттерн tooltip.test.ts; .tsx без
// транспиляции Node не исполняет): блок «Выпуск» — ПОСЛЕДНИЕ колонки и не
// закреплён; скрыт по умолчанию, состояние —
// в браузере под ключом К2; строки «в т.ч. серебро» и «ИТОГО (золото)».
// Числа клеток — ordersTotals.test.ts (общая функция экрана и Excel).

import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const read = (name: string): string => readFileSync(fileURLToPath(new URL(name, import.meta.url)), "utf-8");
const orders = read("./OrdersTable.tsx");
const page = read("../pages/PlanOutputPage.tsx");
const css = read("./screen.css");
const excel = read("./exportExcel.ts");

const RELEASE_KEY = "fin_plan_release_block";

test("038/П.1: блок «Выпуск» — последние колонки (ширина, шапка, тело строки группы)", () => {
  // ширины: rv/dv/dz добавляются после колонок полей месяцев
  const cols = orders.indexOf("const cols: ColumnDef[] = [");
  const monthCols = orders.indexOf("cols.push({ key: `${f}-${mi}`", cols);
  const releaseCols = orders.indexOf('cols.push({ key: "rv", w: CUT_W }', cols);
  assert.ok(cols > 0 && monthCols > cols && releaseCols > monthCols, "rv/dv/dz — после полей месяцев");
  assert.match(orders.slice(releaseCols - 40, releaseCols), /if \(showRelease\) \{\s*$/, "скрытый блок — колонок нет");
  // шапка: заголовок блока «Выпуск / за пересечение» — после заголовков полей
  const fieldHeads = orders.indexOf("const n = f === \"km\" ? openShown.length : shown.length;");
  const blockHead = orders.indexOf('className="mh gsep rcalc"', fieldHeads);
  assert.ok(fieldHeads > 0 && blockHead > fieldHeads, "заголовок блока — после полей");
  const head = orders.slice(blockHead - 120, blockHead + 520);
  for (const text of ["Выпуск", "за пересечение", "Расч. выпуск", "Δвып", "Δзак"]) {
    assert.ok(head.includes(text), `шапка блока: «${text}»`);
  }
  // тело строки группы: клетки блока — после полей месяцев (DOM-порядок = grid)
  const groupCells = orders.indexOf("const releaseCells = release(");
  const groupPush = orders.indexOf("cells.push(...releaseCells);", groupCells);
  assert.ok(groupCells > 0 && groupPush > groupCells);
  assert.ok(
    orders.slice(groupCells, groupPush).includes('for (const f of ["pp", "zu", "km", "ez", "pn"] as const) {'),
    "в строке группы блок идёт после цикла полей месяцев",
  );
  // строки-итоги: после sumCells (поля) — release (блок)
  for (const kind of ["dirhead", "subsum", "itogo"]) {
    const at = orders.indexOf(`if (line.kind === "${kind}") {`);
    assert.ok(at > 0, kind);
    const block = orders.slice(at, orders.indexOf("return cells;", at));
    const sums = block.indexOf("...sumCells(");
    const rel = block.indexOf("...release(");
    assert.ok(sums > 0 && rel > sums, `${kind}: блок «Выпуск» — после полей месяца`);
  }
});

test("038/П.1: блок «Выпуск» не закреплён — sticky только шапка и первые две колонки", () => {
  const allowed = [".fp-toolbar", ".fp-thead", ".fp-th.h1", ".fp-th.h2", ".fp-td.l", ".fp-td.l2"];
  const seen: string[] = [];
  const re = /([^{}]+)\{([^{}]*)\}/g;
  let m: RegExpExecArray | null;
  while ((m = re.exec(css)) !== null) {
    if (!/position:\s*sticky/.test(m[2])) continue;
    const selector = m[1].trim().split(/[,\n]/).pop()!.trim();
    seen.push(selector);
  }
  assert.deepEqual([...new Set(seen)].sort(), [...new Set(allowed)].sort());
  // сам блок стилизован (заголовок — расчётная заливка), без sticky
  assert.match(css, /\.fp-th\.rcalc \{[^}]*background: var\(--fp-calc-bg\)/);
  assert.doesNotMatch(css, /\.rcalc \{[^}]*sticky/);
});

test("038/П.5: умолчание скрыт; ключ К2; кнопка «Выпуск» — после «Серебро», с состоянием и подсказкой", () => {
  // состояние — в браузере, под ключом проекта; умолчание — скрыт
  assert.ok(
    page.includes(`key: "${RELEASE_KEY}",`) && /useLocalStorage<boolean>\(\{\s*key: "fin_plan_release_block",\s*defaultValue: false,?\s*\}\)/.test(page),
    "useLocalStorage: ключ fin_plan_release_block, defaultValue false",
  );
  // пропс обязательный: таблица не решает сама, показан ли блок
  assert.match(orders, /showRelease: boolean;/);
  assert.doesNotMatch(orders, /showRelease\?:/);
  // страница передаёт состояние таблице и Excel следует за кнопкой
  assert.ok(page.includes("showRelease={showRelease}") && page.includes("onShowReleaseChange={setShowRelease}"));
  const exp = page.indexOf("await exportPlanExcel({");
  assert.ok(page.slice(exp, exp + 400).includes("showRelease,"), "Excel следует за кнопкой");
  assert.match(excel, /showRelease: boolean;/);
  assert.match(excel, /const FC = showRelease \? 8 : 5;/);
  // кнопки фильтров: Подряд → Серебро → Выпуск; у «Выпуск» aria-pressed и data-tip
  const chips = orders.slice(orders.indexOf('<span className="grow" />'), orders.indexOf("</div>\n      <GridTable"));
  const pos = ["Подряд", "Серебро", "Выпуск"].map((t) => chips.indexOf(`\n          ${t}\n`));
  assert.ok(pos.every((p) => p > 0) && pos[0] < pos[1] && pos[1] < pos[2], "порядок кнопок: Подряд, Серебро, Выпуск");
  const btn = chips.slice(chips.lastIndexOf("<button", pos[2]), pos[2]);
  assert.ok(btn.includes('aria-pressed={showRelease}') && btn.includes("data-tip="), "кнопка «Выпуск»: aria-pressed + data-tip");
});

test("038/П.2: строки «в т.ч. серебро» и «ИТОГО (золото)»; итоговые строки — по видам строк", () => {
  assert.ok(orders.includes("в т.ч. серебро"));
  assert.ok(orders.includes("ИТОГО (золото)"));
  // итог направления считает rowsTotals по line.rows (только золотые строки набора)
  for (const kind of ["dirhead", "itogo"]) {
    const at = orders.indexOf(`if (line.kind === "${kind}") {`);
    assert.ok(orders.slice(at, at + 200).includes("rowsTotals(vitrine, line.rows,"), `${kind}: суммы — из rowsTotals`);
  }
  const sub = orders.indexOf('if (line.kind === "subsum") {');
  assert.ok(orders.slice(sub, sub + 200).includes("rowsTotals(vitrine, line.rows,"), "subsum: суммы — из rowsTotals");
  // классы строк: направление — итог, «ИТОГО (золото)» — итог, серебро — справочно
  assert.match(orders, /kind === "dirhead" \? "dirhead" : kind === "itogo" \? "sumrow" : kind === "subsum" \? "subsum"/);
  assert.match(css, /\.fp-tr\.subsum \.fp-td \{[^}]*font-style: italic/);
  // старых ручных сумм (Σ всех строк направления, вкл. серебро) в таблице нет
  assert.doesNotMatch(orders, /model\.input\.rows\.filter\(\(r\) => r\.direction === direction\)/);
});

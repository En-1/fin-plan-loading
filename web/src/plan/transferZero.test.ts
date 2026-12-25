// Статические контракты 038/П.7 «ввод 0 = убрать перенос» (решение владельца —
// вариант Б, таблица Р.3 брифа 038): браузерного харнесса у web-набора нет,
// поэтому поведение компонентов проверяется чтением исходника (образец —
// tooltip.test.ts). Логика исходов — drafts.test.ts (applyTransferClear) и
// saveflow.test.ts (0 строкой не уходит); здесь — только проводка до экрана:
//  1) InputCells: инлайн-клетка переноса не запрещает 0, подсказка «0 — снять
//     черновик»;
//  2) dialogs: редактор не отказывает на итоге 0, кнопка «Убрать перенос»;
//  3) PlanOutputPage: ввод 0 (клетка и редактор) идёт в applyTransferClear,
//     четыре сообщения исходов; откат FR-031 из нового правила не зовётся;
//  4) OutputTable: тултип клетки с исходящим черновиком несёт «0 — снять черновик».

import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

function src(p: string): string {
  return readFileSync(fileURLToPath(new URL(p, import.meta.url)), "utf-8");
}
const inputsSrc = src("./InputCells.tsx");
const dialogsSrc = src("./dialogs.tsx");
const tableSrc = src("./OutputTable.tsx");
const pageSrc = src("../pages/PlanOutputPage.tsx");

/** Текст от `start` (включительно) до `end` (эксклюзивно); end=null — до конца файла. */
function between(text: string, start: string, end: string | null): string {
  const i = text.indexOf(start);
  assert.ok(i >= 0, `не найдено «${start}»`);
  if (end == null) return text.slice(i);
  const j = text.indexOf(end, i + start.length);
  assert.ok(j > i, `не найдено «${end}» после «${start}»`);
  return text.slice(i, j);
}

test("038/П.7: инлайн-клетка переноса принимает 0, подсказка «0 — снять черновик»", () => {
  // TrfCell — последняя функция файла: от её начала до конца
  const cell = between(inputsSrc, "export function TrfCell(", null);
  assert.equal(cell.includes("Итог переноса не может быть 0"), false, "запрет 0 снят");
  assert.equal(cell.includes("check={"), false, "TrfCell не передаёт check — 0 выходит в onCommit");
  assert.ok(cell.includes("0 — снять черновик"), "подсказка ввода говорит про 0");
});

test("038/П.7: редактор переноса — итог 0 не отказывает, кнопка «Убрать перенос»", () => {
  const ed = between(dialogsSrc, "export function TransferEditorModal(", "// ─── Форма переноса");
  assert.equal(ed.includes("Итог не может быть 0"), false, "отказ на итоге 0 снят");
  assert.ok(ed.includes('"Убрать перенос"'), "кнопка «Убрать перенос» при итоге 0");
  assert.ok(ed.includes('"Записать черновик"'), "обычная кнопка на месте");
  // действие то же: итог 0 уходит в submit (иначе правило Р.3 жило бы в двух местах)
  assert.ok(ed.includes("onSubmit(b, d)"), "submit уходит в onSubmit как раньше");
  assert.equal(ed.includes("cancelSavedTransfer"), false, "откат FR-031 из редактора не зовётся");
});

test("038/П.7: PlanOutputPage — ввод 0 идёт в applyTransferClear, сообщения четырёх исходов", () => {
  const commit = between(pageSrc, "const commitTrf = (", "const revertCorr = (");
  const editor = between(pageSrc, "const submitTrfEditor = (", "const submitTrfList = (");
  assert.ok(commit.includes("if (v === 0)"), "клетка: ветка ввода 0");
  assert.ok(commit.includes("applyTransferClear("), "клетка: правило Р.3");
  assert.ok(editor.includes("t.mass === 0") && editor.includes("commitTrf(key, 0)"), "редактор: итог 0 — то же правило");
  assert.equal(pageSrc.includes("Итог переноса не может быть 0"), false, "отказ на 0 снят");
  for (const m of [
    "Черновик переноса снят: переноса нет",
    "Черновик снят — перенос возвращён к сохранённому",
    "Сохранённый перенос с экрана не убрать: сервер не принимает нулевой перенос",
    "Переноса не было",
  ]) {
    assert.ok(commit.includes(m), `сообщение исхода «${m}»`);
  }
  // вариант Б: откат (cancels) из нового правила не создаётся; putTransferDraft с 0 не зовётся
  assert.equal(commit.includes("cancelSavedTransfer("), false, "commitTrf не создаёт откат");
  assert.equal(editor.includes("cancelSavedTransfer("), false, "submitTrfEditor не создаёт откат");
});

test("038/П.7: тултип клетки с исходящим черновиком несёт «0 — снять черновик»", () => {
  const tip = between(tableSrc, "function trCellTip(", "/** Клетка «Изм ПВ»");
  assert.ok(tip.includes("0 — снять черновик"), "подсказка в тултипе");
  assert.ok(tip.includes("outDraft ?"), "только когда в клетке есть исходящий черновик");
});

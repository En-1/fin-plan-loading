// Тесты контракта показа тултипов (031/П.5, REQ-5): регрессия 08.12 — «поповер
// не показывается» у значка ± (прежде ⟲) и у коррективки. Класс дефекта
// «z-index/флип/клиппинг» гейты проглядели — здесь он пойман статическим
// контрактом (браузерного харнесса у web-набора нет):
//  1) CSS: ::after-тултипы клеток НЕ клиппируются (overflow у .fp-td — visible;
//     скрытие было корневой причиной: тултип над клеткой резался целиком);
//  2) CSS: лестница слоёв — data-tip 60 < jtip 90 < модалки Mantine 200;
//  3) источники: якоря ±/⋯/коррективка несут подсказки (screen.css не единственный
//     контракт — элементы обязаны нести data-tip/JsTip).

import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const css = readFileSync(fileURLToPath(new URL("./screen.css", import.meta.url)), "utf-8");
const ordersSrc = readFileSync(
  fileURLToPath(new URL("./OrdersTable.tsx", import.meta.url)),
  "utf-8",
);
const inputsSrc = readFileSync(
  fileURLToPath(new URL("./InputCells.tsx", import.meta.url)),
  "utf-8",
);

/** Тело CSS-правила селектора (первое вхождение, фигурные скобки). */
function rule(sel: string): string {
  const i = css.indexOf(sel);
  assert.ok(i >= 0, `правило ${sel} не найдено в screen.css`);
  const open = css.indexOf("{", i);
  const close = css.indexOf("}", open);
  return css.slice(open + 1, close);
}

test("031/П.5: .fp-td не клиппирует ::after-тултипы (overflow visible)", () => {
  const body = rule(".fp-td {");
  assert.equal(body.match(/overflow:\s*[^;]+/)?.[0], "overflow: visible");
  // обёртки клетки тоже не прячут тултип
  assert.equal(rule(".fp-cellwrap {").includes("overflow"), false);
});

test("031/П.5: лестница слоёв тултипов — data-tip 60 < jtip 90 < модалки 200", () => {
  const cssTip = rule(".fp-screen [data-tip]:hover::after,");
  assert.equal(cssTip.match(/z-index:\s*(\d+)/)?.[1], "60");
  const jtip = rule(".fp-jtip {");
  assert.equal(jtip.match(/z-index:\s*(\d+)/)?.[1], "90");
  assert.ok(jtip.includes("position: fixed"), "JsTip — портал вне таблиц");
  // 60 > лестница sticky таблицы (30/20/10) — ::after поверх шапки
  assert.ok(css.includes(".fp-th.h1") && css.includes("z-index: 30"));
  // 90 < модалки Mantine (z-index 200) — поповер не висит над редактором
  // (030/П.6); сам факт проверен ui-check шагом «клик ⋯ скрывает поповер».
});

test("031/П.5: якоря ± (прежде ⟲), ⋯ и клетка коррективки несут подсказки", () => {
  // Кнопка «выровнять перезаказ» (П.6: глиф ±) — тултип пары черновиков
  assert.ok(ordersSrc.includes('className="fp-rez"'), "кнопка fp-rez на месте");
  assert.ok(ordersSrc.includes("data-tip={pairTip}"), "кнопка ± несёт тултип пары");
  assert.ok(ordersSrc.includes(">±<") || /\n\s*±\n/.test(ordersSrc), "глиф ± (⟲ заменён, П.6)");
  assert.ok(ordersSrc.includes('className="fp-rez off"'), "off-маркер недоступности на месте");
  // ⋯ и клетка коррективки (InputCells) — data-tip подсказки
  assert.ok(inputsSrc.includes("data-tip={tip}"), "клетка коррективки несёт подсказку ввода");
  assert.ok(
    inputsSrc.includes('data-tip="Форма: значение, основание, история правок"'),
    "⋯ несёт подсказку формы",
  );
});

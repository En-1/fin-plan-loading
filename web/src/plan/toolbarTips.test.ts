// Тесты тултипов тулбара (038/П.6, REQ-6): контракт «несколько слов» — каждая
// строка ≤ 70 знаков, ≤ 3 строк, ни один текст не пуст — на константах
// toolbarTips.ts и на результатах его функций при реалистичных аргументах
// (согласован / черновик / файловый, «— новая», последний и не-последний слепок,
// число черновиков 0 и 12). Статический контракт Toolbar.tsx и screen.css
// (браузерного харнесса у web-набора нет — паттерн tooltip.test.ts): три
// кнопки-иконки с aria-label, у «Сохранить» нет текста-подписи (иконка + бейдж
// числа), элемент fp-mode снят, тексты тултипов — только из ./toolbarTips,
// тултип поддерживает переносы строк (white-space: pre-line).

import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import {
  APPROVE_TIP,
  basisFieldTip,
  CAPTURE_PLAN_DOT_TIP,
  captureFieldTip,
  EXCEL_TIP,
  FRESH_CAPTURE_TIP,
  FRESH_VERSION_TIP,
  monthChipTip,
  monthLockTip,
  RESET_TIP,
  saveTip,
  statusDotTip,
  TEMPLATE_TIP,
  TIP_LINE_MAX,
  TIP_LINES_MAX,
  UNSAVED_FORMATION_TIP,
  versionFieldTip,
  WINDOW_EARLIER_TIP,
  WINDOW_LATER_TIP,
} from "./toolbarTips.ts";
import { captureSelectOptions, versionListOptions, versionSelectOptions, type VersionOption } from "./toolbarOptions.ts";

const toolbarSrc = readFileSync(fileURLToPath(new URL("./Toolbar.tsx", import.meta.url)), "utf-8");
const css = readFileSync(fileURLToPath(new URL("./screen.css", import.meta.url)), "utf-8");

/** Потолки из брифа П.6 — literals, чтобы контракт не был само ссылочным. */
const LINE_MAX = 70;
const LINES_MAX = 3;

function assertTip(name: string, tip: string | undefined): void {
  const text = tip ?? "";
  assert.ok(text.length > 0, `${name}: текст пуст`);
  const lines = text.split("\n");
  assert.ok(lines.length <= LINES_MAX, `${name}: ${lines.length} строк > ${LINES_MAX}`);
  for (const line of lines) {
    assert.ok(line.trim().length > 0, `${name}: пустая строка`);
    assert.ok(line.length <= LINE_MAX, `${name}: строка «${line}» — ${line.length} знаков > ${LINE_MAX}`);
  }
}

/** Тело CSS-правила селектора (первое вхождение, фигурные скобки) — как tooltip.test.ts. */
function rule(sel: string): string {
  const i = css.indexOf(sel);
  assert.ok(i >= 0, `правило ${sel} не найдено в screen.css`);
  const open = css.indexOf("{", i);
  const close = css.indexOf("}", open);
  return css.slice(open + 1, close);
}

/* ── реалистичные опции (те же конструкторы, что собирают данные тулбара) ────── */

const ver = (load_batch_id: number, iso: string, plan_status: string | null, capture_id: number | null = null): VersionOption =>
  versionSelectOptions([{ load_batch_id, as_of: iso, loaded_at: iso, capture_id, plan_status }])[0];

const agreed = ver(26, "2026-12-11", "agreed"); // «v26 · согласован 11.12»
const draft = ver(35, "2026-12-23", "draft", 66); // «v35 · черновик 23.12»
const file = ver(27, "2026-12-12", null); // «v27 · файл»
const fresh = versionListOptions([], null, [])[0]; // «— новая (чистый лист)»

const caps = captureSelectOptions([
  { capture_id: 67, as_of: "2026-12-25T06:03:00", row_count: 1, plan_count: 0 },
  { capture_id: 66, as_of: "2026-12-24T06:03:00", row_count: 1, plan_count: 3 },
]);

/* ── потолки ────────────────────────────────────────────────────────────────── */

test("038/П.6: потолки тултипа тулбара — 70 знаков в строке, ≤ 3 строк", () => {
  assert.equal(TIP_LINE_MAX, LINE_MAX);
  assert.equal(TIP_LINES_MAX, LINES_MAX);
});

test("038/П.6: константы-тексты тултипов — не пусты, ≤ 3 строк, строка ≤ 70", () => {
  const constants: Record<string, string> = {
    WINDOW_EARLIER_TIP,
    WINDOW_LATER_TIP,
    TEMPLATE_TIP,
    EXCEL_TIP,
    APPROVE_TIP,
    RESET_TIP,
    FRESH_VERSION_TIP,
    FRESH_CAPTURE_TIP,
    UNSAVED_FORMATION_TIP,
    CAPTURE_PLAN_DOT_TIP,
  };
  for (const [name, text] of Object.entries(constants)) {
    assertTip(name, text);
  }
  // «Шаблон» — короткий тултип вместо прежнего title в 86 знаков; «Excel» — 2 строки
  assert.ok(TEMPLATE_TIP.length < 86);
  assert.equal(EXCEL_TIP.split("\n").length, 2);
  assert.ok(EXCEL_TIP.includes("«Выпуск»"), "тултип «Excel» упоминает блок «Выпуск» (П.5)");
});

test("038/П.6: тултип [data-tip] поддерживает переносы строк (white-space: pre-line)", () => {
  // в противном случае «\n» в текстах модуля склеился бы в одну строку
  assert.ok(rule(".fp-screen [data-tip]:hover::after,").includes("white-space: pre-line"));
  assert.ok(rule(".fp-capopt[data-tip]:hover::after,").includes("white-space: pre-line"));
});

/* ── функции модуля на реалистичных аргументах ──────────────────────────────── */

test("038/П.6: точка статуса — «Согласован · эталон» / «Черновик · не эталон»", () => {
  assert.equal(statusDotTip("agreed"), "Согласован · эталон");
  assert.equal(statusDotTip("draft"), "Черновик · не эталон");
  assertTip("statusDotTip(agreed)", statusDotTip("agreed"));
  assertTip("statusDotTip(draft)", statusDotTip("draft"));
});

test("038/П.6: поле «Базис» — «v26 · согласован 11.12», файловый — «v27 · файл»", () => {
  assert.equal(basisFieldTip(agreed), "v26 · согласован 11.12");
  assert.equal(basisFieldTip(draft), "v35 · черновик 23.12");
  assert.equal(basisFieldTip(file), "v27 · файл");
  assert.equal(basisFieldTip(undefined), undefined);
  assert.equal(basisFieldTip(fresh), undefined);
  for (const o of [agreed, draft, file]) assertTip(`basisFieldTip(v${o.load_batch_id})`, basisFieldTip(o));
});

test("038/П.6: поле «Версия» — режим записи тултипом (корректировка / новый план / «— новая»)", () => {
  const corr = versionFieldTip({ modeText: "Корректировка №35", modeIsCorrection: true, isNew: false, version: draft });
  assert.deepEqual(corr.split("\n"), [
    "Корректировка №35",
    "«Сохранить» — новая версия того же плана",
    "v35 · черновик 23.12",
  ]);
  assertTip("versionFieldTip(корректировка)", corr);

  const newPlan = versionFieldTip({ modeText: "Новый план", modeIsCorrection: false, isNew: false, version: file });
  assert.deepEqual(newPlan.split("\n"), ["Новый план", "«Сохранить» создаст новый план", "v27 · файл"]);
  assertTip("versionFieldTip(новый план)", newPlan);

  const freshTip = versionFieldTip({ modeText: "Новый план", modeIsCorrection: false, isNew: true, version: fresh });
  assert.deepEqual(freshTip.split("\n"), ["— новая (чистый лист)", "«Сохранить» создаст новый план"]);
  assertTip("versionFieldTip(— новая)", freshTip);

  // без опции версии текст режима всё равно поднимается тултипом
  const noOpt = versionFieldTip({ modeText: "Корректировка №35", modeIsCorrection: true, isNew: false, version: undefined });
  assert.equal(noOpt.split("\n").length, 2);
  assertTip("versionFieldTip(без опции)", noOpt);

  // длинный, но реалистичный номер — в потолок
  const longNo = versionFieldTip({ modeText: "Корректировка №1234567890", modeIsCorrection: true, isNew: false, version: draft });
  assertTip("versionFieldTip(длинный номер)", longNo);
});

test("038/П.6: поле «Слепок» — данные среза; последний — «Последний по умолчанию»", () => {
  const latest = captureFieldTip(caps[0], caps);
  assert.equal(latest, "Слепок #67 · 25.12 06:03 · срез факта\nПоследний по умолчанию");
  assertTip("captureFieldTip(последний)", latest);

  const stale = captureFieldTip(caps[1], caps);
  assert.equal(stale, "Слепок #66 · 24.12 06:03 · срез факта");
  assertTip("captureFieldTip(не последний)", stale);

  assert.equal(captureFieldTip(undefined, caps), undefined);
});

test("038/П.6: «Сохранить · черновиков: N» — тултип и aria-label повторяют число бейджа (0 и 12)", () => {
  assert.equal(saveTip(0), "Сохранить · черновиков: 0");
  assert.equal(saveTip(12), "Сохранить · черновиков: 12");
  assertTip("saveTip(0)", saveTip(0));
  assertTip("saveTip(12)", saveTip(12));
});

test("038/П.6: чипы месяцев — показать/скрыть, открыть/закрыть", () => {
  assert.equal(monthChipTip(true), "Скрыть колонки месяца");
  assert.equal(monthChipTip(false), "Показать колонки месяца");
  assert.equal(monthLockTip(true), "Месяц открыт для ввода — нажми, чтобы закрыть");
  assert.equal(monthLockTip(false), "Месяц закрыт для ввода — нажми, чтобы открыть");
  for (const t of [monthChipTip(true), monthChipTip(false), monthLockTip(true), monthLockTip(false)]) {
    assertTip("чипы месяцев", t);
  }
});

/* ── статический контракт Toolbar.tsx и screen.css ──────────────────────────── */

/** Блок JSX кнопки <Button … onClick={…} …>…</Button> без комментариев. */
function buttonBlock(onClick: string): string {
  const i = toolbarSrc.indexOf(onClick);
  assert.ok(i >= 0, `в Toolbar.tsx нет кнопки с ${onClick}`);
  const open = toolbarSrc.lastIndexOf("<Button", i);
  const close = toolbarSrc.indexOf("</Button>", i);
  return toolbarSrc
    .slice(open, close)
    .replace(/\{\/\*[\s\S]*?\*\/\}/g, "")
    .replace(/\/\*[\s\S]*?\*\//g, "");
}

test("038/П.6: «Согласовать» и «Отмена» — кнопки-иконки с aria-label, без текста-подписи", () => {
  const approve = buttonBlock("onClick={props.onApprove}");
  assert.ok(approve.includes('aria-label="Согласовать"'));
  assert.ok(approve.includes("data-tip={APPROVE_TIP}"));
  assert.ok(approve.includes("styles={icoStyles("), "зелёный тон рамки/глифа");
  assert.ok(!/[А-Яа-яЁё]/.test(approve.replace(/aria-label="[^"]*"/g, "")), "подписи нет — только глиф");

  const reset = buttonBlock("onClick={props.onResetDrafts}");
  assert.ok(reset.includes('aria-label="Отмена"'));
  assert.ok(reset.includes("data-tip={RESET_TIP}"));
  assert.ok(reset.includes("disabled={props.draftCount === 0}"), "гаснет при 0 черновиков — как было");
  assert.ok(!/[А-Яа-яЁё]/.test(reset.replace(/aria-label="[^"]*"/g, "")), "подписи нет — только глиф");
});

test("038/П.6: «Сохранить» — иконка и бейдж числа, без текста-подписи; тултип и aria-label с числом", () => {
  const save = buttonBlock("onClick={props.onSave}");
  assert.ok(save.includes("<IconDeviceFloppy"), "глиф — дискета");
  assert.ok(save.includes('className="fp-badge-n fp-badge-corner">{props.draftCount}'), "бейдж числа в углу");
  assert.ok(save.includes("aria-label={saveLabel}"), "aria-label повторяет число");
  assert.ok(save.includes("data-tip={saveLabel}"), "тултип повторяет число");
  assert.ok(toolbarSrc.includes("const saveLabel = saveTip(props.draftCount);"), "число бейджа = число тултипа");
  assert.ok(save.includes("disabled={!props.canEdit || props.draftCount === 0}"), "логика disabled прежняя");
  assert.ok(save.includes("loading={props.saving ?? false}"), "логика loading прежняя");
  assert.ok(!save.includes("leftSection"), "иконка — содержимым кнопки, бейдж рядом");
  assert.ok(!/[А-Яа-яЁё]/.test(save.replace(/aria-label=\{saveLabel\}/g, "")), "текста-подписи «Сохранить» нет");
  // заливка — primary (нет variant="outline"), как единственная залитая
  assert.ok(!save.includes('variant="outline"'));
  assert.ok(toolbarSrc.includes("styles={ICO_STYLES}"));
});

test("038/П.6: кнопки-иконки — квадрат 28×28 (styles ICO_STYLES)", () => {
  assert.ok(/width:\s*28,\s*minWidth:\s*28,\s*height:\s*28,\s*padding:\s*0,\s*overflow:\s*"visible"/.test(toolbarSrc));
  // в loading inner не прячется (бейдж виден всегда), гаснет только глиф
  assert.ok(/inner:\s*\{\s*opacity:\s*1,\s*transform:\s*"none"\s*\}/.test(toolbarSrc));
  assert.equal(rule(".fp-screen [data-loading] .fp-ico-glyph {").match(/opacity:\s*[^;]+/)?.[0], "opacity: 0");
  // бейдж числа — в правом верхнем углу за рамкой; базовое правило .fp-badge-n цело
  const corner = rule(".fp-badge-n.fp-badge-corner {");
  assert.ok(corner.includes("position: absolute"));
  assert.ok(corner.includes("top: -5px") && corner.includes("right: -5px"));
  const base = rule(".fp-badge-n {");
  assert.ok(base.includes("min-width: 18px") && base.includes("height: 18px"));
});

test("038/П.6: элемент fp-mode в тулбаре снят — режим несёт тултип поля «Версия»", () => {
  assert.ok(!toolbarSrc.includes("fp-mode"), "в Toolbar.tsx нет .fp-mode");
  assert.ok(!css.includes(".fp-mode {"), "в screen.css нет правила .fp-mode");
  assert.ok(toolbarSrc.includes("data-tip={versionFieldTip({"), "тултип поля «Версия» — режим записи");
  assert.ok(/modeText:\s*props\.modeText,\s*modeIsCorrection:\s*props\.modeIsCorrection,/.test(toolbarSrc));
  // режим корректировки виден голубым фоном поля: класс corr на обёртке
  assert.ok(toolbarSrc.includes('" corr"'), "класс corr на обёртке поля «Версия»");
  const corr = rule(".fp-screen .fp-tfwrap.corr .fp-tfinput {");
  assert.ok(corr.includes("background-color: var(--fp-calc-bg)"));
});

test("038/П.6: точки статуса — ВНУТРИ полей (обёртка .fp-tfwrap, absolute, клик сквозь)", () => {
  // точки «есть свежая версия» / «несохранённое формирование» / «есть свежий слепок» не потеряны
  for (const cls of ['className="fp-unsaved-dot"', 'className="fp-fresh-dot" data-tip={FRESH_VERSION_TIP}', 'className="fp-fresh-dot" data-tip={FRESH_CAPTURE_TIP}']) {
    assert.ok(toolbarSrc.includes(cls), `в Toolbar.tsx есть ${cls}`);
  }
  assert.ok((toolbarSrc.match(/<FieldDot\b/g) ?? []).length === 3, "три точки внутри полей: Базис, Версия, Слепок");
  const dot = rule(".fp-screen .fp-tfwrap > .fp-tfdot {");
  assert.ok(dot.includes("position: absolute"), "точка — absolute внутри обёртки поля");
  assert.ok(dot.includes("pointer-events: none"), "клик сквозь точку — поле открывается по всей площади");
  // поле — одноэтажное, 28px (И.10), отступ слева под точку
  const input = rule(".fp-screen .fp-tfinput {");
  assert.ok(input.includes("height: 28px") && input.includes("min-height: 28px"));
  assert.ok(rule(".fp-screen .fp-tfwrap.hasdot .fp-tfinput {").includes("padding-left: 22px"));
});

test("038/П.6: тексты тултипов тулбара — только из ./toolbarTips (без литералов и title)", () => {
  assert.ok(toolbarSrc.includes('from "./toolbarTips";'));
  assert.ok(!/\btitle="/.test(toolbarSrc), "нативных title в тулбаре нет — единый механизм data-tip");
  assert.ok(!/\btitle=\{/.test(toolbarSrc));
  // ни одного кириллического литерала в атрибуте тултипа: все — выражения из модуля
  assert.ok(!/data-tip="[^"]*[А-Яа-яЁё][^"]*"/.test(toolbarSrc));
  // «Шаблон» и «Excel» — кнопки без изменений: прежние вид и подписи, только тултип из модуля
  const tpl = buttonBlock("onClick={props.onDownloadBasisTemplate}");
  assert.ok(tpl.includes("<IconFileText size={14} />") && tpl.includes("data-tip={TEMPLATE_TIP}"));
  assert.ok(tpl.includes('variant="default"') && tpl.includes('size="xs"'));
  const xl = buttonBlock("onClick={props.onExport}");
  assert.ok(xl.includes("leftSection={<IconDownload size={14} />}") && xl.includes("⤓ Excel"));
  assert.ok(xl.includes("data-tip={EXCEL_TIP}"));
  assert.ok(xl.includes('variant="default"') && xl.includes('size="xs"'));
});

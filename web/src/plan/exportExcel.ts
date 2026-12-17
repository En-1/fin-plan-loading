// Экспорт «⤓ Excel» экрана «План выпуска» (П.3 часть 5, REQ-6 брифа 024; чек-лист
// I.17, ФД §7 примечание «выгрузка Excel»): книга собирается НА КЛИЕНТЕ из состояния
// экрана — «что видно — то и выгружается» (месяцы, замки, фильтры строк). Листы:
// «Заказы», «Выпуск», «Правки» (черновики: строка, месяц, старое → новое, основание)
// и «Сравнение итогов»; шапка каждого листа — подпись среза (слепок, базис, окно,
// дата выгрузки). 033/REQ-7е: экранные колонки отчётной пачки — «Расч. выпуск»/
// «Δвып»/«Δзак» («Заказы», итог направления за пересечение) и «Изм ПВ»
// («Выпуск», итог за пересечение). Числа — граммы/2 знака ЧИСЛОВЫМ форматом (не текстом). NULL-ячейки —
// ЧИСЛОМ 0 (031/П.8, решение владельца 08.12: колонки суммируются — «—» ломал сумму);
// на ЭКРАНЕ «—» остаётся (правило NULL ≠ 0 экрана не меняется — fmt формул).
//
// Серверного эндпоинта НЕТ — файл операторский артефакт «как на экране», не
// контрактный обмен (бэкенд не участвует). exceljs — новая зависимость web/,
// грузится ДИНАМИЧЕСКИ: в основной чанк не входит (в vite.config — отдельный чанк
// «exceljs»), в node:test резолвится из node_modules как CJS-модуль.
//
// Состав: ЧИСТЫЙ сборщик buildPlanWorkbook/planExportFilename (node:test, без DOM) +
// тонкая выгрузка exportPlanExcel — Blob + <a download> по паттерну fetchAndDownload
// (web/src/api.ts:394-419), но БЕЗ серверного запроса: файл собран здесь.

import { draftBase, CODE_TO_VITRINE, type ScreenModel } from "./model.ts";
import { dateShort, monthMeta } from "./months.ts";
import { pvChange, r2, releaseOrders, releaseOutput, type Vitrine } from "./formulas.ts";
import type { Drafts } from "./drafts.ts";
import type { Cell, Workbook, Worksheet } from "exceljs";

// ─── Загрузка exceljs (однократно; Node и Vite оба отдают модуль через default) ──

type ExcelJsModule = typeof import("exceljs");

let exceljsPromise: Promise<ExcelJsModule> | null = null;

async function loadExcelJs(): Promise<ExcelJsModule> {
  if (!exceljsPromise) {
    exceljsPromise = import("exceljs").then((mod) => {
      const m = mod as ExcelJsModule & { default?: ExcelJsModule };
      // Node (CJS-интероп) и браузерная сборка Vite (UMD) кладут модуль в default;
      // именованные экспорты — вариант на случай esbuild-инференса.
      return m.Workbook ? m : (m.default ?? m);
    });
  }
  return exceljsPromise;
}

// ─── Вход сборки: состояние экрана (то, что видно) ────────────────────────────

/** «Что видно — то и выгружается»: показанные месяцы, замки, фильтры строк, черновики. */
export interface PlanExportInput {
  model: ScreenModel;
  /** Витрина ЖИВОГО экрана (с черновиками поверх сохранённых входов). */
  vitrine: Vitrine;
  drafts: Drafts;
  /** Индексы ПОКАЗАННЫХ месяцев (срез столбцов экрана). */
  selected: number[];
  /** Замки месяцев: колонки «Коррект ручная» — только открытых показанных. */
  locks: boolean[];
  /** Индекс месяца отнесения остатков (селект шапки «Остатки», В2: вся сумма
   *  входит в плановый выпуск только этого месяца). */
  ostAssign: number;
  /** Фильтры строк таблицы заказов (Подряд/Серебро). */
  filters: { pod: boolean; silver: boolean };
  /** Подпись базиса («v101» / «—»). */
  basisLabel: string;
  /** Момент выгрузки: подпись шапки + имя файла + метки книги (детерминизм). */
  now: Date;
}

/** Формат масс: граммы, 2 знака, ЧИСЛО (группировка — по локали Excel). */
const NUM_FMT = "#,##0.00";
const NUM_FMT0 = "#,##0"; // В5/П.9: корректировка — вывод 0 знаков (ввод и запись в БД — 2 знака)
const pad2 = (n: number): string => String(n).padStart(2, "0");

/** Локальная метка «25.11.2026 17:15» — дата выгрузки. */
function localStamp(d: Date): string {
  return `${pad2(d.getDate())}.${pad2(d.getMonth() + 1)}.${d.getFullYear()} ${pad2(d.getHours())}:${pad2(d.getMinutes())}`;
}

/** Имя файла: fin-plan_plan-vypuska_ГГГГ-ММ-ДД.xlsx (экран целиком — обе страницы). */
export function planExportFilename(now: Date): string {
  return `fin-plan_plan-vypuska_${now.getFullYear()}-${pad2(now.getMonth() + 1)}-${pad2(now.getDate())}.xlsx`;
}

/** Подпись среза в шапке листа: слепок, базис, окно, дата выгрузки. */
function sliceSignature(input: PlanExportInput): string {
  const snap = input.model.snapshot.snapshot;
  const months = input.model.months;
  const windowLabel = months.length
    ? `${monthMeta(months[0]).short}–${monthMeta(months[months.length - 1]).short}`
    : "—";
  const shownLabel = input.selected.length
    ? input.selected.map((mi) => monthMeta(months[mi]).short).join(", ")
    : "—";
  const snapLabel = snap
    ? `слепок #${snap.capture_id} от ${dateShort(snap.as_of)} ${snap.as_of.slice(11, 16)}`
    : "слепок: —";
  // В6/П.5: нет базисной версии — «План прошлый» из годового ФП; подпись честно
  // отражает происхождение («что видно — то и выгружается»).
  const basisNote = input.model.ppFromAnnual
    ? `${input.basisLabel} (План прошлый — из годового ФП)`
    : input.basisLabel;
  return (
    `План выпуска · ${snapLabel} · базис ${basisNote} · окно ${windowLabel}` +
    ` (${months.length} мес., показано: ${shownLabel}) · выгрузка ${localStamp(input.now)}`
  );
}

// ─── Общие клетки ─────────────────────────────────────────────────────────────

/** Масса: число с форматом 2 знака; NULL → 0 ЧИСЛОМ (031/П.8: колонки файла
 *  суммируются; экран показывает «—» — правило NULL ≠ 0 живёт в fmt формул). */
function massCell(cell: Cell, v: number | null): void {
  cell.value = v ?? 0;
  cell.numFmt = NUM_FMT;
}

/** Корректировка (В5/П.9): вывод 0 знаков — только показ, значение не меняется;
 *  NULL → 0 ЧИСЛОМ (031/П.8 — как massCell). */
function corrCell(cell: Cell, v: number | null): void {
  cell.value = v ?? 0;
  cell.numFmt = NUM_FMT0;
}

/** Текст слева (метки строк). */
function leftCell(cell: Cell, text: string, bold = false): void {
  cell.value = text;
  if (bold) cell.font = { bold: true };
}

/** Ячейка шапки: полужирная, по центру. */
function thCell(ws: Worksheet, row: number, col: number, text: string): void {
  const c = ws.getCell(row, col);
  c.value = text;
  c.font = { bold: true };
  c.alignment = { horizontal: "center", vertical: "middle", wrapText: true };
}

/** Строка 1 листа — подпись среза (merge на всю ширину) + ширины колонок. */
function sheetHeader(ws: Worksheet, signature: string, widths: number[]): void {
  ws.mergeCells(1, 1, 1, widths.length);
  const c = ws.getCell(1, 1);
  c.value = signature;
  c.font = { italic: true, size: 10, color: { argb: "FF595959" } };
  c.alignment = { vertical: "middle", wrapText: true };
  ws.getRow(1).height = 24;
  widths.forEach((w, i) => {
    ws.getColumn(i + 1).width = w;
  });
}

// ─── Лист «Заказы» (блок А, как OrdersTable) ──────────────────────────────────

type OrdersField = "pp" | "zu" | "km" | "ez" | "pn";
const ORDERS_FIELDS: OrdersField[] = ["pp", "zu", "km", "ez", "pn"];
const ORDERS_TITLES: Record<OrdersField, string> = {
  pp: "План прошлый",
  zu: "ЗаяУтв",
  km: "Коррект ручная",
  ez: "ЕщеЗаяв",
  pn: "План новый",
};

function buildOrdersSheet(ws: Worksheet, input: PlanExportInput): void {
  const { model, vitrine, selected, locks, filters } = input;
  const months = model.months;
  const openShown = selected.filter((i) => locks[i]);

  // 033/REQ-7е: «Расч. выпуск»/«Δвып»/«Δзак» — одномоментные колонки
  // направления за пересечение (как OrdersTable): пересечение = месяцы окна
  // с плановыми строками базиса; Δ — от блока basis_repro (воспроизведение,
  // REQ-2; Коды справочника → имена витрины).
  const basisMonths = new Set(model.snapshot.basis_plan.map((r) => r.period));
  const repro = new Map<string, { pv: number; pn: number }>();
  for (const item of model.snapshot.basis_repro ?? []) {
    const dir = CODE_TO_VITRINE[item.direction_code] ?? item.direction_code;
    repro.set(dir, { pv: Number(item.pv), pn: Number(item.pn) });
  }

  // Колонки полей после 7 служебных: km — только открытые показанные месяцы
  // (как на экране: «Коррект ручная» появляется с открытием замка).
  const spec: { field: OrdersField; mi: number }[] = [];
  for (const f of ORDERS_FIELDS) {
    for (const mi of f === "km" ? openShown : selected) spec.push({ field: f, mi });
  }
  sheetHeader(ws, sliceSignature(input), [20, 26, 14, 14, 14, 13, 13, ...spec.map(() => 13)]);

  // Шапка (строки 2–3): поле сверху, месяц снизу; служебные — вертикальный merge.
  const snap = model.snapshot.snapshot;
  const todayShort = snap ? dateShort(snap.as_of).slice(0, 5) : "—";
  ws.mergeCells(2, 1, 3, 1);
  thCell(ws, 2, 1, "Направление");
  ws.mergeCells(2, 2, 3, 2);
  thCell(ws, 2, 2, "Группа");
  ws.mergeCells(2, 3, 3, 3);
  thCell(ws, 2, 3, `ЗаяНеСогл (на ${todayShort})`);
  ws.mergeCells(2, 4, 3, 4);
  thCell(ws, 2, 4, `Остатки (Σ за слепок)`);
  // 033/REQ-7е: три одномоментные колонки направления (экран OrdersTable).
  ws.mergeCells(2, 5, 3, 5);
  thCell(ws, 2, 5, "Расч. выпуск (за пересечение)");
  ws.mergeCells(2, 6, 3, 6);
  thCell(ws, 2, 6, "Δвып (за пересечение)");
  ws.mergeCells(2, 7, 3, 7);
  thCell(ws, 2, 7, "Δзак (за пересечение)");
  for (const f of ORDERS_FIELDS) {
    const first = spec.findIndex((s) => s.field === f);
    const count = spec.filter((s) => s.field === f).length;
    if (count === 0) continue;
    const col = 8 + first;
    if (count > 1) ws.mergeCells(2, col, 2, col + count - 1);
    thCell(ws, 2, col, ORDERS_TITLES[f]);
  }
  spec.forEach((s, i) => {
    thCell(ws, 3, 8 + i, monthMeta(months[s.mi]).short);
  });

  const rowCalc = (direction: string, group: string, mi: number) =>
    vitrine.rowCalc.get(`${direction}|${group}`)![mi];

  let r = 4;
  for (const direction of model.dirOrder) {
    const rowsOfDir = model.input.rows.filter((row) => row.direction === direction);
    if (!rowsOfDir.length) continue;

    // Заголовок направления с итогами — включая СКРЫТОЕ серебро (как на экране).
    let ns: number | null = null;
    let os = 0;
    let osHas = false;
    for (const row of rowsOfDir) {
      if (row.nesogl != null) ns = (ns ?? 0) + row.nesogl;
      for (const m of months) {
        const ost = row.months[m]?.ost;
        if (ost != null) {
          os += ost;
          osHas = true;
        }
      }
    }
    ws.mergeCells(r, 1, r, 2);
    leftCell(ws.getCell(r, 1), direction, true);
    massCell(ws.getCell(r, 3), ns);
    massCell(ws.getCell(r, 4), osHas ? r2(os) : null);
    // 033/REQ-7е: расчётный выпуск (REQ-1) и дельты от воспроизведения
    // (REQ-2) — как в заголовке направления на экране; без basis_repro
    // дельты НЕ заполняются (как «Изм от» без базиса, В11/П.3).
    const rv = releaseOutput(vitrine.dirCalc.get(direction), months, basisMonths);
    massCell(ws.getCell(r, 5), rv);
    if (repro.size === 0) {
      ws.getCell(r, 6).value = null;
      ws.getCell(r, 7).value = null;
    } else {
      massCell(ws.getCell(r, 6), r2((rv ?? 0) - (repro.get(direction)?.pv ?? 0)));
      massCell(
        ws.getCell(r, 7),
        r2(releaseOrders(vitrine.rowCalc, direction, months, basisMonths) - (repro.get(direction)?.pn ?? 0)),
      );
    }
    spec.forEach((s, i) => {
      const cell = ws.getCell(r, 8 + i);
      if (s.field === "km") {
        let v: number | null = null;
        let has = false;
        for (const row of rowsOfDir) {
          const c = rowCalc(direction, row.group, s.mi);
          if (c.km != null) {
            v = (v ?? 0) + c.km;
            has = true;
          }
        }
        massCell(cell, has ? v : null);
      } else {
        let v = 0;
        for (const row of rowsOfDir) {
          const c = rowCalc(direction, row.group, s.mi);
          if (s.field === "pp") v += c.pp ?? 0;
          if (s.field === "zu") v += c.zu ?? 0;
          if (s.field === "ez") v += c.ez;
          if (s.field === "pn") v += c.pn;
        }
        massCell(cell, r2(v));
      }
    });
    r += 1;

    // Группы: золото всегда, серебро — фильтром (как на экране).
    const gold = rowsOfDir.filter((row) => model.groupMetal.get(row.group) !== "Серебро");
    const silver = rowsOfDir.filter((row) => model.groupMetal.get(row.group) === "Серебро");
    const emitGroup = (row: (typeof rowsOfDir)[number], isSilver: boolean): void => {
      const per = vitrine.rowCalc.get(`${row.direction}|${row.group}`)!;
      leftCell(ws.getCell(r, 1), isSilver ? "" : row.direction);
      leftCell(ws.getCell(r, 2), model.groupName.get(row.group) ?? row.group);
      massCell(ws.getCell(r, 3), row.nesogl);
      massCell(
        ws.getCell(r, 4),
        months.reduce<number | null>((acc, m) => {
          const v = row.months[m]?.ost;
          return v == null ? acc : (acc ?? 0) + v;
        }, null),
      );
      // 033/REQ-7е: rv/Δ — итог НАПРАВЛЕНИЯ (строка заголовка); для строки
      // группы на экране «—» — в файле 0 (031/П.8, колонки суммируются).
      massCell(ws.getCell(r, 5), null);
      massCell(ws.getCell(r, 6), null);
      massCell(ws.getCell(r, 7), null);
      spec.forEach((s, i) => {
        const c = per[s.mi];
        const cell = ws.getCell(r, 8 + i);
        if (s.field === "pp") massCell(cell, c.pp);
        else if (s.field === "zu") massCell(cell, c.zu);
        // серебро: ввод заблокирован — «—» (как на экране)
        else if (s.field === "km") corrCell(cell, isSilver ? null : c.km);
        else if (s.field === "ez") massCell(cell, c.ez);
        else massCell(cell, c.pn);
      });
      r += 1;
    };
    for (const row of gold) emitGroup(row, false);
    if (filters.silver) for (const row of silver) emitGroup(row, true);

    // «В тч подряд» = ЗаяУтвД (фильтр «Подряд»): справочно, только поле ЗаяУтв.
    const hasDavalka = rowsOfDir.some((row) =>
      months.some(
        (m) => (row.months[m]?.zayaUtvD ?? 0) !== 0 || row.months[m]?.zayaUtvD != null,
      ),
    );
    if (filters.pod && hasDavalka) {
      leftCell(ws.getCell(r, 1), "");
      leftCell(ws.getCell(r, 2), "В тч подряд (Д)");
      massCell(ws.getCell(r, 3), null);
      massCell(ws.getCell(r, 4), null);
      // 033/REQ-7е: rv/Δ — итог направления, справочная строка — «—» → 0.
      massCell(ws.getCell(r, 5), null);
      massCell(ws.getCell(r, 6), null);
      massCell(ws.getCell(r, 7), null);
      spec.forEach((s, i) => {
        if (s.field === "zu") {
          let v = 0;
          for (const row of rowsOfDir) v += row.months[months[s.mi]]?.zayaUtvD ?? 0;
          massCell(ws.getCell(r, 8 + i), r2(v));
        } else {
          massCell(ws.getCell(r, 8 + i), null);
        }
      });
      r += 1;
    }
  }

  ws.views = [{ state: "frozen", xSplit: 2, ySplit: 3 }];
}

// ─── Лист «Выпуск» (блок Б, как OutputTable) ──────────────────────────────────

type OutputField = "zap" | "brak" | "ez" | "tr" | "pv";
const OUTPUT_FIELDS: OutputField[] = ["zap", "brak", "ez", "tr", "pv"];
const OUTPUT_TITLES: Record<OutputField, string> = {
  zap: "Запущено",
  brak: "Брак",
  ez: "ЕщеЗаяв",
  tr: "Перенос",
  pv: "Плановый выпуск",
};

function buildOutputSheet(ws: Worksheet, input: PlanExportInput): void {
  const { model, vitrine, selected, ostAssign } = input;
  const months = model.months;

  // 033/REQ-7е: «Изм ПВ» (REQ-5, как OutputTable): пересечение окна с базисом
  // и «Итого»-строки базиса по группе×месяцу (bp, model.ts:145-150); месяца
  // в bp нет — 0. Базис не выбран — колонка не заполняется (как «Изм от»).
  const basisMonths = new Set(model.snapshot.basis_plan.map((r) => r.period));
  const hasBasis = model.snapshot.basis.selected != null;
  const bpMap = (group: string): ReadonlyMap<string, number> => {
    const m = new Map<string, number>();
    const g = model.input.groups.find((x) => x.group === group);
    if (g) {
      for (const [month, v] of Object.entries(g.months)) {
        if (v != null && v.bp != null) m.set(month, v.bp);
      }
    }
    return m;
  };

  const spec: { field: OutputField; mi: number }[] = [];
  for (const f of OUTPUT_FIELDS) {
    for (const mi of selected) spec.push({ field: f, mi });
  }
  sheetHeader(ws, sliceSignature(input), [26, 14, ...spec.map(() => 13), 14]);

  ws.mergeCells(2, 1, 3, 1);
  thCell(ws, 2, 1, "Группа");
  ws.mergeCells(2, 2, 3, 2);
  thCell(ws, 2, 2, `Остатки (отнесение: ${monthMeta(months[ostAssign]).short})`);
  // 033/REQ-7е: итоговая колонка за пересечение (не по месяцам, как на экране).
  ws.mergeCells(2, 3 + spec.length, 3, 3 + spec.length);
  thCell(ws, 2, 3 + spec.length, "Изм ПВ (за пересечение)");
  for (const f of OUTPUT_FIELDS) {
    const first = spec.findIndex((s) => s.field === f);
    const count = spec.filter((s) => s.field === f).length;
    const col = 3 + first;
    if (count > 1) ws.mergeCells(2, col, 2, col + count - 1);
    thCell(ws, 2, col, OUTPUT_TITLES[f]);
  }
  spec.forEach((s, i) => {
    thCell(ws, 3, 3 + i, monthMeta(months[s.mi]).short);
  });

  const allGroups = [...model.goldGroups, ...model.silverGroups];
  let r = 4;
  for (const group of allGroups) {
    const g = vitrine.groups.get(group)!;
    leftCell(ws.getCell(r, 1), model.groupName.get(group) ?? group);
    massCell(ws.getCell(r, 2), g[0]?.ostTotal ?? null);
    spec.forEach((s, i) => {
      const c = g[s.mi];
      const cell = ws.getCell(r, 3 + i);
      if (s.field === "zap") massCell(cell, c.zap);
      else if (s.field === "brak") massCell(cell, c.brak);
      else if (s.field === "ez") massCell(cell, c.ez);
      else if (s.field === "tr") massCell(cell, c.tr);
      else massCell(cell, c.pv);
    });
    // 033/REQ-7е: «Изм ПВ» строки = ПВ группы − «Итого»-строки базиса за
    // пересечение (pvChange, REQ-5); без базиса — не заполняется.
    if (hasBasis) {
      massCell(
        ws.getCell(r, 3 + spec.length),
        pvChange(vitrine.groups.get(group), bpMap(group), months, basisMonths),
      );
    }
    r += 1;
  }

  // Итого: чистая строка (как на экране); золото-группы (В4/П.4 — серебро видно
  // строками, в ИТОГО не входит); «Перенос» — «—», если всех золото-групп 0.
  leftCell(ws.getCell(r, 1), "Итого", true);
  let ost = 0;
  let ostHas = false;
  for (const group of model.goldGroups) {
    const v = vitrine.groups.get(group)?.[0]?.ostTotal;
    if (v != null) {
      ost += v;
      ostHas = true;
    }
  }
  massCell(ws.getCell(r, 2), ostHas ? r2(ost) : null);
  spec.forEach((s, i) => {
    let v = 0;
    let has = s.field !== "tr";
    for (const group of model.goldGroups) {
      const c = vitrine.groups.get(group)![s.mi];
      if (s.field === "zap") v += c.zap ?? 0;
      if (s.field === "brak") v += c.brak;
      if (s.field === "ez") v += c.ez;
      if (s.field === "tr") {
        v += c.tr;
        has = has || c.tr !== 0;
      }
      if (s.field === "pv") v += c.pv;
    }
    massCell(ws.getCell(r, 3 + i), has ? r2(v) : null);
  });

  // 033/REQ-7е: «Изм ПВ» Итого — по золотым группам (как ПВ-итог строки,
  // OutputTable); без базиса — не заполняется.
  if (hasBasis) {
    let ipSum = 0;
    for (const group of model.goldGroups) {
      const per = vitrine.groups.get(group);
      const bp = bpMap(group);
      for (let mi = 0; mi < months.length; mi++) {
        if (!basisMonths.has(months[mi])) continue;
        const d = per?.[mi];
        if (d) ipSum += d.pv;
        ipSum -= bp.get(months[mi]) ?? 0;
      }
    }
    massCell(ws.getCell(r, 3 + spec.length), r2(ipSum));
  }

  ws.views = [{ state: "frozen", xSplit: 1, ySplit: 3 }];
}

// ─── Лист «Правки» (черновики: строка, месяц, старое → новое, основание) ──────

function buildEditsSheet(ws: Worksheet, input: PlanExportInput): void {
  const { model, drafts } = input;
  sheetHeader(ws, sliceSignature(input), [16, 34, 18, 14, 14, 40]);
  const HEAD = ["Вид", "Строка", "Месяц", "Старое", "Новое", "Основание"];
  HEAD.forEach((t, i) => thCell(ws, 2, i + 1, t));

  const groupName = (code: string): string => model.groupName.get(code) ?? code;
  const savedTransferMass = (group: string, from: string, to: string): number | null =>
    model.savedManual.transfers.find(
      (t) => t.group === group && t.from === from && t.to === to,
    )?.mass ?? null;

  const rows: {
    kind: string;
    line: string;
    month: string;
    old: number | null;
    fresh: number;
    basis: string;
  }[] = [];

  // Корректировки: абсолют по ключу направление × группа × месяц.
  for (const d of drafts.corrections) {
    rows.push({
      kind: "Корректировка",
      line: `${d.direction} × ${groupName(d.group)}`,
      month: monthMeta(d.month).short,
      old: draftBase(model, d.direction, d.group, d.month),
      fresh: d.value,
      basis: d.basis ?? "",
    });
  }
  // Переносы X → X+1: знаковая масса (033/П.6); «старое» — сохранённый перенос
  // того же ключа (черновик его перекрывает — Р-8, превью обязано совпадать
  // с пост-сохранённым).
  for (const d of drafts.transfers) {
    rows.push({
      kind: "Перенос",
      line: groupName(d.group),
      month: `${monthMeta(d.from).short} → ${monthMeta(d.to).short}`,
      old: savedTransferMass(d.group, d.from, d.to),
      fresh: d.mass,
      basis: d.basis ?? "",
    });
  }
  // Откаты сохранённых переносов (FR-031): отменяющая запись — итог 0.
  for (const d of drafts.cancels) {
    rows.push({
      kind: "Откат переноса",
      line: groupName(d.group),
      month: `${monthMeta(d.from).short} → ${monthMeta(d.to).short}`,
      old: savedTransferMass(d.group, d.from, d.to),
      fresh: 0,
      basis: d.basis ?? "",
    });
  }

  let r = 3;
  if (!rows.length) {
    ws.mergeCells(r, 1, r, HEAD.length);
    leftCell(ws.getCell(r, 1), "Черновиков нет — правок не вводилось");
    return;
  }
  for (const row of rows) {
    leftCell(ws.getCell(r, 1), row.kind);
    leftCell(ws.getCell(r, 2), row.line);
    leftCell(ws.getCell(r, 3), row.month);
    // В5/П.9: корректировка — вывод 0 знаков; переносы/откаты — как масса, 2 знака
    const cell = row.kind === "Корректировка" ? corrCell : massCell;
    cell(ws.getCell(r, 4), row.old);
    cell(ws.getCell(r, 5), row.fresh);
    leftCell(ws.getCell(r, 6), row.basis);
    r += 1;
  }

  ws.views = [{ state: "frozen", ySplit: 2 }];
}

// ─── Лист «Сравнение итогов» (стр. 2, как CmpTable) ───────────────────────────

type CmpField = "god" | "oper" | "izg" | "izd";
const CMP_FIELDS: CmpField[] = ["god", "oper", "izg", "izd"];

function buildCmpSheet(ws: Worksheet, input: PlanExportInput): void {
  const { model, vitrine, selected } = input;
  const months = model.months;

  // В8/П.7: дата «Изм от …» — as_of базисной версии; базиса нет — без даты.
  const basisAsOf = model.snapshot.basis.selected?.as_of ?? null;
  const izdTitle = basisAsOf ? `Изм от «${dateShort(basisAsOf).slice(0, 5)}»` : "Изм от";

  const spec: { field: CmpField; mi: number }[] = [];
  for (const mi of selected) {
    for (const f of CMP_FIELDS) spec.push({ field: f, mi });
  }
  sheetHeader(ws, sliceSignature(input), [26, ...spec.map(() => 14)]);

  ws.mergeCells(2, 1, 3, 1);
  thCell(ws, 2, 1, "Группа");
  const titles: Record<CmpField, string> = {
    god: "Год ФП",
    oper: "ОПЕР ФП",
    izg: "Изм от Года",
    izd: izdTitle,
  };
  selected.forEach((mi, j) => {
    const col = 2 + j * CMP_FIELDS.length;
    ws.mergeCells(2, col, 2, col + CMP_FIELDS.length - 1);
    thCell(ws, 2, col, monthMeta(months[mi]).short);
  });
  spec.forEach((s, i) => {
    thCell(ws, 3, 2 + i, titles[s.field]);
  });

  // Строки: золото-группы, ИТОГО (только золото), затем серебро (как на экране).
  const lineGroups: (string | null)[] = [
    ...model.goldGroups,
    null,
    ...model.silverGroups,
  ];
  let r = 4;
  for (const group of lineGroups) {
    const isItogo = group == null;
    leftCell(
      ws.getCell(r, 1),
      isItogo ? "ИТОГО" : (model.groupName.get(group) ?? group),
      isItogo,
    );
    const universe = isItogo ? model.goldGroups : [group!];
    spec.forEach((s, i) => {
      let god: number | null = null;
      let oper = 0;
      let bp: number | null = null;
      for (const g of universe) {
        const c = vitrine.groups.get(g)?.[s.mi];
        if (c) {
          if (c.god != null) god = (god ?? 0) + c.god;
          // В7/П.6: «Оперативный ФП» = плановый выпуск живого расчёта
          oper += c.pv;
          // В11/П.3 (026): план базисной версии = Σ «План прошлый» строк группы
          if (c.bp != null) bp = (bp ?? 0) + c.bp;
        }
      }
      const cell = ws.getCell(r, 2 + i);
      if (s.field === "god") massCell(cell, god);
      else if (s.field === "oper") massCell(cell, r2(oper));
      else if (s.field === "izg") massCell(cell, god != null ? r2(oper - god) : null);
      // В11/П.3 (026): «Изм от» = Оперативный − план базисной версии («—» — месяц
      // без строк базиса); без базиса — пусто целиком (ячейка не заполняется).
      else if (basisAsOf) massCell(cell, bp != null ? r2(oper - bp) : null);
    });
    r += 1;
  }

  ws.views = [{ state: "frozen", xSplit: 1, ySplit: 3 }];
}

// ─── Сборка книги и выгрузка ──────────────────────────────────────────────────

/**
 * Книга Excel из состояния экрана: 4 листа — «Заказы», «Выпуск», «Правки»,
 * «Сравнение итогов». Метки книги (created/modified) — от входа `now`, не от
 * «сейчас»: повторная генерация того же состояния байт-в-байт совпадает.
 */
export async function buildPlanWorkbook(input: PlanExportInput): Promise<Workbook> {
  const ExcelJS = await loadExcelJs();
  const wb = new ExcelJS.Workbook();
  wb.creator = "fin-plan";
  wb.created = input.now;
  wb.modified = input.now;
  buildOrdersSheet(wb.addWorksheet("Заказы"), input);
  buildOutputSheet(wb.addWorksheet("Выпуск"), input);
  buildEditsSheet(wb.addWorksheet("Правки"), input);
  buildCmpSheet(wb.addWorksheet("Сравнение итогов"), input);
  return wb;
}

// ─── Детерминизм байтов: канонизация zip-меток времени ────────────────────────
//
// exceljs пишет zip через JSZip, который штампует каждую запись моментом
// генерации (DOS-время, разрешение 2 с): «та же книга через 3 секунды»
// отличалась бы байтами. API для даты записи у writeBuffer нет — вписываем
// DOS-время входа `now` во все записи (локальные заголовки и центральный
// каталог) сами; обход строго по размерам записей, без поиска сигнатур в данных.

/** DOS-время/дата (локальное, схема JSZip): [time, date], 2 байта каждое. */
function dosDateTime(d: Date): [number, number] {
  const time =
    ((d.getHours() & 0x1f) << 11) | ((d.getMinutes() & 0x3f) << 5) | (Math.floor(d.getSeconds() / 2) & 0x1f);
  const date =
    (((d.getFullYear() - 1980) & 0x7f) << 9) | (((d.getMonth() + 1) & 0x0f) << 5) | (d.getDate() & 0x1f);
  return [time & 0xffff, date & 0xffff];
}

/**
 * Переписать метки времени zip-записей на `now` (in place). Возврат false —
 * встретилась неожиданная структура (например, data descriptor): буфер
 * не тронут, детерминизм в этом прогоне не гарантируется.
 */
function canonicalizeZipDates(buf: Uint8Array, now: Date): boolean {
  const view = new DataView(buf.buffer, buf.byteOffset, buf.byteLength);
  const [t, d] = dosDateTime(now);
  const LOC = 0x04034b50; // local file header
  const CEN = 0x02014b50; // central directory header
  let p = 0;
  // Локальные заголовки подряд: шагаем по compressed size (JSZip дескрипторы
  // не пишет — размеры в заголовке).
  while (p + 30 <= buf.length) {
    if (view.getUint32(p, true) !== LOC) break;
    const flags = view.getUint16(p + 6, true);
    if (flags & 0x08) return false; // data descriptor — размеры после данных
    view.setUint16(p + 10, t, true);
    view.setUint16(p + 12, d, true);
    const nameLen = view.getUint16(p + 26, true);
    const extraLen = view.getUint16(p + 28, true);
    p += 30 + nameLen + extraLen + view.getUint32(p + 18, true);
  }
  // Центральный каталог до EOCD.
  while (p + 46 <= buf.length) {
    if (view.getUint32(p, true) !== CEN) break;
    view.setUint16(p + 12, t, true);
    view.setUint16(p + 14, d, true);
    const nameLen = view.getUint16(p + 28, true);
    const extraLen = view.getUint16(p + 30, true);
    const commentLen = view.getUint16(p + 32, true);
    p += 46 + nameLen + extraLen + commentLen;
  }
  return true;
}

/**
 * Буфер xlsx книги с каноническими метками: метки книги и zip-записей — от
 * `now`. Повторная генерация того же состояния — байт-в-байт тот же файл.
 */
export async function writePlanBuffer(wb: Workbook, now: Date): Promise<Uint8Array<ArrayBuffer>> {
  const raw = await wb.xlsx.writeBuffer();
  const bytes = new Uint8Array(raw);
  const pristine = bytes.slice();
  if (!canonicalizeZipDates(bytes, now)) {
    // нестандартный ZIP (data descriptor): файл как есть, без канонизации
    return pristine;
  }
  return bytes;
}

/**
 * «⤓ Excel»: собрать книгу из состояния экрана и отдать файл пользователю.
 * Blob + <a download> — паттерн fetchAndDownload (web/src/api.ts), но БЕЗ
 * серверного запроса: файл целиком собран на клиенте.
 */
export async function exportPlanExcel(input: PlanExportInput): Promise<void> {
  const wb = await buildPlanWorkbook(input);
  const buffer = await writePlanBuffer(wb, input.now);
  const blob = new Blob([buffer], {
    type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
  });
  const objectUrl = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = objectUrl;
  link.download = planExportFilename(input.now);
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(objectUrl);
}

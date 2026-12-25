// Блок А «Заказы по направлениям» (спека §3.2, ФД §7): двухуровневая шапка
// (верх — блоки полей 1 уровня, низ — месяцы), одномоментные ЗаяНеСогл/Остатки
// сразу после группы (объединённая ячейка на оба ряда), порядок блоков решения
// владельца и4: ЗаяНеСогл → План прошлый → ЗаяУтв → Коррект ручная (только
// незакрытые) → ЕщеЗаяв → План новый. «Коррект 1С» колонки НЕТ (решение 23.11).
//
// 038 (волна правок живой приёмки 033):
//  • П.1 — блок «Выпуск» («Расч. выпуск» / «Δвып» / «Δзак») — ПОСЛЕДНИЕ колонки
//    таблицы, не закреплён; заполнен и в строках направлений, и в строках групп
//    (пара «направление × группа»); Σ золотых групп = итогу направления;
//  • П.2 — итог направления, «ИТОГО (золото)» и все их поля — только золотые
//    строки при любом положении «Подряд / Серебро»; серебро — своими строками и
//    справочной строкой «в т.ч. серебро»;
//  • П.5 — кнопка «Выпуск» (рядом с «Серебро») скрывает/показывает блок; по
//    умолчанию скрыт, состояние — в браузере (PlanOutputPage).
// Числа экрана и Excel — одна функция (`ordersTotals.ts`).

import { type ReactNode } from "react";

import { fmt, fmtC } from "./formulas";
import { addMonths, monthMeta, nextMonthInWindow } from "./months";
import type { ScreenModel } from "./model";
import type { OrdersRowInput, Vitrine } from "./formulas";
import { CellNum, CellText, cellCls } from "./Cells";
import { CUT_W, COL_W, DIR_W, GROUP_W, GridTable, INPUT_W, Th, type ColumnDef } from "./GridTable";
import { corrKey, type Drafts } from "./drafts";
import { CorrCell, type EditingCell } from "./InputCells";
import { draftBase, isGoldGroup } from "./model";
import {
  buildOrdersLines,
  directionRelease,
  pairRelease,
  readRepro,
  rowsTotals,
  silverRelease,
  totalRelease,
  type OrdersFilters,
  type OrdersLine,
  type ReleaseCell,
  type RowsTotals,
} from "./ordersTotals";

const monthShort = (key: string): string => monthMeta(key).short;

const TIPS = {
  ns: "ЗаяНеСогл — факт несогласованных заказов, срез на дату слепка. Справочно (прогноз закрытия), в расчёт не входит",
  os: "Остатки к запуску — сумма за весь слепок, одной суммой (В9): назначение месяца отнесения — в блоке «Выпуск по группам»",
  rv: "Расч. выпуск за пересечение окна с базисом, без переносов · только золото",
  dv: "Δвып = Расч. выпуск − выпуск базиса (воспроизведение) · только золото",
  dz: "Δзак = Σ План новый − Σ План новый базиса (воспроизведение) · только золото",
  releaseBlock:
    "Блок «Выпуск» — за пересечение окна с базисом\nПоследние колонки · скрытие — кнопка «Выпуск»",
  releaseToggle:
    "Блок «Выпуск»: последние колонки, не закреплён\nСкрыт по умолчанию · запоминается в браузере · Excel следует",
  dirHead: "Итог направления — только золото (сумма золотых строк)",
  dirHeadSilver: "Серебро — справочно, строка «в т.ч. серебро»",
  itogo: "ИТОГО: только золото (Σ итогов направлений)",
  itogoSilver: "серебро — строкой «в т.ч. серебро»",
  silver: "Сумма серебро-строк · справочно, вне итога",
  groupRow: "Строка группы",
  groupSilver: "Серебро-группа · справочно, вне итога",
  svc: "Справочная строка · вне выпуска и Δ",
  pp: "План прошлый — базис: оперативный план по прошлому ФП, выбранная версия",
  ppAnnual: "План прошлый — годовой ФП (базисной версии нет, В6); месяцы без данных ГФП — «—»",
  zu: "ЗаяУтв — факт утверждённых заказов из слепка",
  km: "Коррект ручная — абсолют в граммах, только по открытым месяцам. Клик по клетке — быстрый ввод, ⋯ или двойной клик — форма с основанием",
  ez: "ЕщеЗаяв = План прошлый − ЗаяУтв + Коррект ручная; первый открытый месяц: недобор последнего закрытого вливается (M0+M1). Может быть отрицательным (перезаказ)",
  pn: "План новый = ЗаяУтв + ЕщеЗаяв (баланс «Заказы»)",
};

/** Управляющие пропсы ввода таблицы заказов (П.3): черновики + инлайн-клетка. */
export interface OrdersInputProps {
  drafts: Drafts;
  editing: EditingCell | null;
  onCorrEdit: (key: { direction: string; group: string; mi: number }) => void;
  onCorrCommit: (key: { direction: string; group: string; mi: number }, v: number) => void;
  onInlineCancel: () => void;
  onCorrForm: (key: { direction: string; group: string; mi: number }) => void;
  onCorrRevert: (key: { direction: string; group: string; mi: number }) => void;
  /** 030/П.3: кнопка «выровнять перезаказ» на ЕщеЗаяв < 0 — пара черновиков;
   *  031/П.6: глиф ± (прежде ⟲ — решение владельца 08.12: понятность без обучения). */
  onReorder: (key: { direction: string; group: string; mi: number }) => void;
}

interface OrdersTableProps {
  model: ScreenModel;
  vitrine: Vitrine;
  selected: number[]; // индексы показанных месяцев
  locks: boolean[];
  filters: OrdersFilters;
  onFiltersChange: (filters: OrdersFilters) => void;
  /** 038/П.5: блок «Выпуск» показан (умолчание и хранение — PlanOutputPage). */
  showRelease: boolean;
  onShowReleaseChange: (shown: boolean) => void;
  basisLabel: string;
  snapshotId: number | null;
  todayShort: string; // «19.11» — дата слепка для одномоментной колонки
  input: OrdersInputProps;
}

function ezFormulaTip(
  row: OrdersRowInput,
  mi: number,
  months: string[],
  locks: boolean[],
  fo: number,
  km: number | null,
): string {
  if (!locks[mi]) return "Месяц закрыт: ЕщеЗаяв = 0 (месяц материализован)";
  const cur = row.months[months[mi]];
  if (fo === mi && mi > 0) {
    const prev = row.months[months[mi - 1]];
    return (
      `ЕщеЗаяв(${monthShort(months[mi])}) = [ПланПрошлый(${monthShort(months[mi - 1])}) ` +
      `${fmt(prev?.planPrev ?? 0)} + ПланПрошлый(${monthShort(months[mi])}) ${fmt(cur?.planPrev ?? 0)}] − ` +
      `[ЗаяУтв(${monthShort(months[mi - 1])}) ${fmt(prev?.zayaUtv ?? 0)} + ЗаяУтв(${monthShort(months[mi])}) ` +
      `${fmt(cur?.zayaUtv ?? 0)}] + КорректРучная ${fmtC(km ?? 0)} — недобор ${monthShort(months[mi - 1])} вливается (ФД §4)`
    );
  }
  return (
    `ЕщеЗаяв = План прошлый ${fmt(cur?.planPrev ?? 0)} − ЗаяУтв ${fmt(cur?.zayaUtv ?? 0)}` +
    (km != null ? ` + Коррект ручная ${fmtC(km)}` : " + Коррект ручная")
  );
}

/** Клетка Δ (033/REQ-2, паттерн izd CmpTable:170-176): цвет по знаку,
 *  жирная; null — пусто (nullv, «Изм от» без базиса). */
function DeltaCell({ v, tip }: { v: number | null; tip: string }): ReactNode {
  return (
    <div
      className={cellCls("fp-td", "num", "c-calc", v == null && "nullv")}
      style={{ color: v != null && v < 0 ? "var(--fp-danger)" : "var(--fp-ok)", fontWeight: 600 }}
      data-tip={tip}
    >
      {v == null ? "" : fmt(v)}
    </div>
  );
}

/** Три клетки блока «Выпуск»: «Расч. выпуск» + Δвып + Δзак (038/П.1). */
function ReleaseCells({ cell, tip }: { cell: ReleaseCell; tip: string }): ReactNode[] {
  return [
    <CellNum key="rv" v={cell.rv} calc sep tip={`${TIPS.rv}\n${tip}`} />,
    <DeltaCell key="dv" v={cell.dv} tip={`${TIPS.dv}\n${tip}`} />,
    <DeltaCell key="dz" v={cell.dz} tip={`${TIPS.dz}\n${tip}`} />,
  ];
}

export function OrdersTable({
  model,
  vitrine,
  selected,
  locks,
  filters,
  onFiltersChange,
  showRelease,
  onShowReleaseChange,
  basisLabel,
  snapshotId,
  todayShort,
  input,
}: OrdersTableProps) {
  const months = model.months;
  const shown = selected;
  const openShown = shown.filter((i) => locks[i]);
  // 033/REQ-1: пересечение периодов — месяцы окна, в которых у базиса есть
  // плановые строки (basis_plan снимка читается уже по окну). Базиса нет —
  // пересечения нет: колонка «Расч. выпуск» пуста («—», как «Изм от»).
  const basisMonths = new Set(model.snapshot.basis_plan.map((r) => r.period));
  // 033/REQ-2 → 038/П.1: воспроизведение базиса — серверный блок (итоги
  // направлений и разрез пар; код справочника → имя витрины).
  const repro = readRepro(model.snapshot);
  // В6/П.5: ГФП-фолбэк — «План прошлый» из annual_plan (нет базисной версии):
  // тег в шапке блока + отличимый фон клеток + пометка месяцев без ГФП.
  const ppAnnual = model.ppFromAnnual;
  const ppTip = (v: number | null): string =>
    ppAnnual
      ? v == null
        ? "План прошлый — годовой ФП (базиса нет, В6); ГФП на месяц нет — пусто (—)"
        : "План прошлый — годовой ФП annual_plan (базиса нет, В6)"
      : `План прошлый (базис ${basisLabel})`;

  // 038/П.2: строки — по фильтрам «Подряд / Серебро»; итог направления и
  // «ИТОГО (золото)» — только золотые строки при любом фильтре, серебро —
  // своими строками и справочной строкой «в т.ч. серебро».
  const lines: OrdersLine[] = buildOrdersLines(model, months, filters);
  const silverVisible = lines.some((line) => line.kind === "subsum");

  // Колонки: Направление | Группа | ЗаяНеСогл | Остатки | поля × месяцы |
  // Выпуск (038/П.1: блок — ПОСЛЕДНИЕ колонки, не закреплён; тело — в порядке
  // блоков шапки). Коррект ручная — только незакрытые месяцы.
  const cols: ColumnDef[] = [
    { key: "dir", w: DIR_W },
    { key: "group", w: GROUP_W },
    { key: "ns", w: CUT_W },
    { key: "os", w: CUT_W },
  ];
  for (const f of ["pp", "zu", "km", "ez", "pn"] as const) {
    for (const mi of f === "km" ? openShown : shown) {
      cols.push({ key: `${f}-${mi}`, w: f === "km" ? INPUT_W : COL_W });
    }
  }
  if (showRelease) {
    cols.push({ key: "rv", w: CUT_W }, { key: "dv", w: CUT_W }, { key: "dz", w: CUT_W });
  }

  // ── шапка ──
  const header: ReactNode[] = [];
  header.push(
    <Th key="h-dir" col={1} row="span2" className="h1 l" tip="Направление витрины (PQ-переработка канала)">
      Направление
    </Th>,
    <Th key="h-group" col={2} row="span2" className="h2 l" style={{ borderRight: "2px solid var(--fp-sep)" }}>
      Группа
    </Th>,
    <Th key="h-ns" col={3} row="span2" className="span2" tip={TIPS.ns}>
      ЗаяНеСогл
      <span className="cutsub">на {todayShort}</span>
    </Th>,
    <Th key="h-os" col={4} row="span2" className="span2" tip={TIPS.os}>
      Остатки
      <span className="cutsub">Σ за слепок</span>
    </Th>,
  );
  let col = 5;
  for (const f of ["pp", "zu", "km", "ez", "pn"] as const) {
    const n = f === "km" ? openShown.length : shown.length;
    if (n === 0) continue;
    header.push(
      <Th
        key={`h-${f}`}
        col={col}
        span={n}
        row="r1"
        className="mh gsep"
        tip={f === "pp" && ppAnnual ? TIPS.ppAnnual : TIPS[f]}
      >
        {f === "pp" ? "План прошлый" : f === "zu" ? "ЗаяУтв" : f === "km" ? "Коррект ручная" : f === "ez" ? "ЕщеЗаяв" : "План новый"}
      </Th>,
    );
    col += n;
  }
  // 038/П.1 (И.1, И.7): блок «Выпуск» — последние колонки; заголовок блока —
  // по центру, подзаголовок «за пересечение».
  if (showRelease) {
    header.push(
      <Th key="h-rel" col={col} span={3} row="r1" className="mh gsep rcalc" tip={TIPS.releaseBlock}>
        Выпуск
        <span className="cutsub">за пересечение</span>
      </Th>,
      <Th key="h-rv" col={col} row="r2" className="rcalc" tip={TIPS.rv}>
        Расч. выпуск
      </Th>,
      <Th key="h-dv" col={col + 1} row="r2" className="rcalc" tip={TIPS.dv}>
        Δвып
      </Th>,
      <Th key="h-dz" col={col + 2} row="r2" className="rcalc" tip={TIPS.dz}>
        Δзак
      </Th>,
    );
  }
  for (const f of ["pp", "zu", "km", "ez", "pn"] as const) {
    let first = true;
    for (const mi of f === "km" ? openShown : shown) {
      const month = months[mi];
      const cls = cellCls("r2", f === "km" || locks[mi] ? "mo" : "mc", first && "gsep");
      header.push(
        <Th
          key={`hm-${f}-${mi}`}
          col={cols.findIndex((c) => c.key === `${f}-${mi}`) + 1}
          row="r2"
          className={cls}
          tip={locks[mi] ? "Месяц открыт" : "Месяц закрыт: ввод недоступен"}
        >
          {monthShort(month)}
        </Th>,
      );
      first = false;
    }
  }

  // ── тело ──
  const rc = (dir: string, group: string) => vitrine.rowCalc.get(`${dir}|${group}`)!;

  /** Поля месяца строки-итога (направление / «в т.ч. серебро» / ИТОГО): Σ строк
   *  набора по показанным месяцам. */
  const sumCells = (totals: RowsTotals, tipOf: (field: string) => string | undefined): ReactNode[] => {
    const cells: ReactNode[] = [];
    for (const f of ["pp", "zu", "km", "ez", "pn"] as const) {
      let first = true;
      for (const mi of f === "km" ? openShown : shown) {
        const value = totals[f][f === "km" ? openShown.indexOf(mi) : shown.indexOf(mi)];
        const has = f !== "km" || value != null;
        cells.push(
          <div
            key={`${f}-${mi}`}
            className={cellCls(
              "fp-td",
              "num",
              first && "gsep",
              f !== "zu" && f !== "pp" && "c-calc",
              f === "km" && !has && "nullv",
              f === "pp" && ppAnnual && "annual",
              f === "pn" && (value ?? 0) < 0 && "neg",
            )}
            data-tip={tipOf(f)}
          >
            {/* 030/П.9 (backlog 205, решение 025 «вывод 0 знаков»): агрегат
                «Коррект ручная» уровня направления — как клетки строк (fmtC),
                сумма видимых клеток = показанный итог. */}
            {f === "km" ? fmtC(has ? value : null) : fmt(value)}
          </div>,
        );
        first = false;
      }
    }
    return cells;
  };

  const release = (cell: ReleaseCell, tip: string): ReactNode[] =>
    showRelease ? ReleaseCells({ cell, tip }) : [];

  const renderLine = (line: OrdersLine): ReactNode => {
    if (line.kind === "dirhead") {
      const totals = rowsTotals(vitrine, line.rows, months, shown, openShown);
      // Серебро-строки направления скрыты фильтром — подсказка в тултипе итога.
      const hasSilver = model.input.rows.some(
        (row) => row.direction === line.direction && !isGoldGroup(model, row.group),
      );
      const tip = hasSilver ? `${TIPS.dirHead}\n${TIPS.dirHeadSilver}` : TIPS.dirHead;
      const cells: ReactNode[] = [
        <div key="d" className="fp-td l" style={{ gridColumn: "1 / span 2" }} data-tip={tip}>
          {line.direction}
        </div>,
        <div key="ns" className={cellCls("fp-td", "num", totals.ns == null && "nullv")} data-tip={`${TIPS.ns}\nСумма золотых строк`}>
          {fmt(totals.ns)}
        </div>,
        <div key="os" className={cellCls("fp-td", "num", totals.os == null && "nullv")} data-tip={`${TIPS.os}\nСумма золотых строк`}>
          {fmt(totals.os)}
        </div>,
      ];
      cells.push(
        ...sumCells(totals, (f) =>
          f === "ez"
            ? "ЕщеЗаяв = Σ золотых строк направления"
            : f === "pn"
              ? "План новый = ЗаяУтв + ЕщеЗаяв"
              : f === "pp"
                ? ppTip(null)
                : f === "zu"
                  ? `Факт утверждённых заказов, слепок #${snapshotId}`
                  : "Коррект ручная, Σ золотых строк",
        ),
      );
      cells.push(...release(directionRelease(vitrine, line.direction, months, basisMonths, repro), "Итог направления · только золото"));
      return cells;
    }

    if (line.kind === "subsum") {
      const totals = rowsTotals(vitrine, line.rows, months, shown, openShown);
      const cells: ReactNode[] = [
        <div key="d" className="fp-td l" />,
        <div key="g" className="fp-td l2" data-tip={TIPS.silver}>
          в т.ч. серебро
        </div>,
        <CellNum key="ns" v={totals.ns} tip={TIPS.silver} />,
        <CellNum key="os" v={totals.os} tip={TIPS.silver} />,
      ];
      cells.push(...sumCells(totals, () => TIPS.silver));
      cells.push(...release(silverRelease(vitrine, line.direction, months, basisMonths, repro), TIPS.silver));
      return cells;
    }

    if (line.kind === "itogo") {
      const totals = rowsTotals(vitrine, line.rows, months, shown, openShown);
      const cells: ReactNode[] = [
        <div
          key="d"
          className="fp-td l"
          style={{ gridColumn: "1 / span 2" }}
          data-tip={silverVisible ? `${TIPS.itogo}\n${TIPS.itogoSilver}` : TIPS.itogo}
        >
          ИТОГО (золото)
        </div>,
        <div key="ns" className={cellCls("fp-td", "num", totals.ns == null && "nullv")} data-tip={`${TIPS.ns}\nСумма золотых строк`}>
          {fmt(totals.ns)}
        </div>,
        <div key="os" className={cellCls("fp-td", "num", totals.os == null && "nullv")} data-tip={`${TIPS.os}\nСумма золотых строк`}>
          {fmt(totals.os)}
        </div>,
      ];
      cells.push(
        ...sumCells(totals, (f) =>
          f === "ez"
            ? "ЕщеЗаяв = Σ золотых строк всех направлений"
            : f === "pn"
              ? "План новый = Σ золотых строк всех направлений"
              : f === "pp"
                ? ppTip(null)
                : f === "zu"
                  ? `Факт утверждённых заказов, слепок #${snapshotId}`
                  : "Коррект ручная, Σ золотых строк",
        ),
      );
      cells.push(...release(totalRelease(vitrine, months, basisMonths, repro), "ИТОГО · только золото"));
      return cells;
    }

    if (line.kind === "davalka") {
      const cells: ReactNode[] = [
        <div key="d" className="fp-td l" />,
        <div key="g" className="fp-td l2">
          В тч подряд <span className="fp-ag" data-tip="ЗаяУтвД: ЗаяУтв с видом договора «Д» (давальческое)">Д</span>
        </div>,
        <div key="ns" className="fp-td num nullv" data-tip="Несогласованных заказов в срезе нет (—)">
          —
        </div>,
        <div key="os" className="fp-td num nullv">
          —
        </div>,
      ];
      for (const f of ["pp", "zu", "km", "ez", "pn"] as const) {
        let first = true;
        for (const mi of f === "km" ? openShown : shown) {
          let v: number | null = null;
          if (f === "zu") {
            for (const row of line.rows) v = (v ?? 0) + (row.months[months[mi]]?.zayaUtvD ?? 0);
          }
          cells.push(
            <div
              key={`${f}-${mi}`}
              className={cellCls("fp-td", "num", first && "gsep", f !== "zu" && "nullv", f === "zu" && "svc")}
              data-tip={f === "zu" ? "ЗаяУтвД — давальческие договоры, справочно (не входит в расчёт)" : undefined}
            >
              {f === "zu" ? fmt(v) : "—"}
            </div>,
          );
          first = false;
        }
      }
      // 038/П.1 (В12): справочная строка — вне выпуска и Δ.
      if (showRelease) {
        for (const key of ["rv", "dv", "dz"]) {
          cells.push(<CellNum key={key} v={null} sep={key === "rv"} tip={TIPS.svc} />);
        }
      }
      return cells;
    }

    // group row
    const row = line.row;
    const per = rc(row.direction, row.group);
    const isSilver = line.isSilver;
    const cells: ReactNode[] = [
      <CellText key="d" variant="l">
        {isSilver ? "" : row.direction}
      </CellText>,
      <CellText key="g" variant="l2">
        {model.groupName.get(row.group) ?? row.group}
        {isSilver && (
          <span className="fp-ag" data-tip="Серебро-группа: металл — производный группы (PQ); не входит в итог направления (038/П.2)">
            Ag
          </span>
        )}
      </CellText>,
      <CellNum
        key="ns"
        v={row.nesogl}
        tip={row.nesogl == null ? "Несогласованных заказов в срезе нет (—)" : `Справочно: прогноз закрытия несогласованных, срез на ${todayShort}`}
      />,
      <CellNum
        key="os"
        v={months.reduce<number | null>((acc, m) => {
          const v = row.months[m]?.ost;
          return v == null ? acc : (acc ?? 0) + v;
        }, null)}
        tip={months.every((m) => row.months[m]?.ost == null) ? "Остатков к запуску за слепок нет (—)" : "Остатки к запуску — Σ за весь слепок (В9)"}
      />,
    ];
    // 038/П.1: строка группы — три колонки своей пары «направление × группа»
    // (ПОСЛЕДНИЕ колонки, после полей месяцев); серебро — справочно, вне итога.
    const releaseCells = release(
      pairRelease(vitrine, row.direction, row.group, months, basisMonths, repro),
      isSilver ? TIPS.groupSilver : TIPS.groupRow,
    );
    for (const f of ["pp", "zu", "km", "ez", "pn"] as const) {
      let first = true;
      for (const mi of f === "km" ? openShown : shown) {
        const c = per[mi];
        if (f === "pp") {
          cells.push(
            <CellNum key={`pp-${mi}`} v={c.pp} sep={first} annual={ppAnnual} tip={ppTip(c.pp)} />,
          );
        } else if (f === "zu") {
          cells.push(<CellNum key={`zu-${mi}`} v={c.zu} sep={first} tip={`Факт утверждённых заказов, слепок #${snapshotId}`} />);
        } else if (f === "km") {
          // 030/П.5 (Q4 закрыта решением «разрешить»): серебро-строки вводимы
          // как обычные; правило «серебро не входит в итог направления» (038/П.2)
          // ввода не касается.
          {
            const key = { direction: row.direction, group: row.group, mi };
            const month = months[mi];
            const isEditing =
              input.editing?.kind === "corr" &&
              input.editing.direction === row.direction &&
              input.editing.group === row.group &&
              input.editing.mi === mi;
            const draft =
              input.drafts.corrections.find((dc) =>
                corrKey(dc.direction, dc.group, dc.month) === corrKey(row.direction, row.group, month),
              ) ?? null;
            const savedValue = draftBase(model, row.direction, row.group, month);
            cells.push(
              <CorrCell
                key={`km-${mi}`}
                sep={first}
                editing={isEditing}
                value={c.km}
                oldValue={savedValue}
                draft={draft}
                ariaLabel={`Корректировка объёма заказов · ${row.direction} × ${
                  model.groupName.get(row.group) ?? row.group
                } · ${monthMeta(month).label}${c.km == null ? " · не задано" : ` · ${fmtC(c.km)} г`}`}
                onEdit={() => input.onCorrEdit(key)}
                onCommit={(v) => input.onCorrCommit(key, v)}
                onCancel={input.onInlineCancel}
                onOpenForm={() => input.onCorrForm(key)}
                onRevert={() => input.onCorrRevert(key)}
              />,
            );
          }
        } else if (f === "ez") {
          const ezTip = ezFormulaTip(row, mi, months, locks, vitrine.fo, c.km);
          if (c.ez >= 0) {
            cells.push(
              <CellNum key={`ez-${mi}`} v={c.ez} calc sep={first} tip={ezTip} />,
            );
          } else {
            // 030/П.3: перезаказ (ЕщеЗаяв < 0 — заявок больше плана) — кнопка ±
            // (031/П.6: ⟲ заменён на ± — пара черновиков +N/−N читается в глифе).
            // «выровнять»: пара черновиков X: +|Ez| / X+1: −|Ez| (обычные
            // корректировки П.2). X+1 обязан быть в окне и ОТКРЫТ — иначе
            // кнопка скрыта, остаётся маркер-подсказка с причиной.
            const monthX = months[mi];
            const nextKey = addMonths(monthX, 1);
            const next = nextMonthInWindow(months, locks, mi);
            const n = Math.abs(c.ez);
            const groupName = model.groupName.get(row.group) ?? row.group;
            const pairTip =
              `Выровнять перезаказ ±: пара черновиков корректировок` +
              ` +${fmt(n)} ${monthShort(monthX)} / −${fmt(n)} ${monthShort(nextKey)}` +
              ` — ЕщеЗаяв(${monthShort(monthX)}) = 0, ЕщеЗаяв(${monthShort(nextKey)}) − ${fmt(n)}` +
              ` (основание не требуется)`;
            cells.push(
              <div
                key={`ez-${mi}`}
                className={cellCls("fp-td", "num", "c-calc", "neg", first && "gsep")}
                data-tip={ezTip}
              >
                <div className="fp-cellwrap">
                  <span className="fp-ezv">{fmt(c.ez)}</span>
                  {next.key != null && next.open ? (
                    <button
                      type="button"
                      className="fp-rez"
                      aria-label={`Выровнять перезаказ: ${row.direction} × ${groupName}, ${monthShort(monthX)}`}
                      data-tip={pairTip}
                      onClick={() =>
                        input.onReorder({ direction: row.direction, group: row.group, mi })
                      }
                    >
                      ±
                    </button>
                  ) : (
                    <span
                      className="fp-rez off"
                      data-tip={
                        next.key == null
                          ? `Перезаказ недоступен: ${monthShort(nextKey)} вне окна — пара черновиков не создаётся`
                          : `Перезаказ недоступен: ${monthShort(nextKey)} закрыт (замок) — пара черновиков не создаётся`
                      }
                    >
                      ±
                    </span>
                  )}
                </div>
              </div>,
            );
          }
        } else {
          cells.push(
            <CellNum
              key={`pn-${mi}`}
              v={c.pn}
              calc
              neg={c.pn < 0}
              sep={first}
              tip={`План новый = ЗаяУтв ${fmt(c.zu ?? 0)} + ЕщеЗаяв ${fmt(c.ez)}`}
            />,
          );
        }
        first = false;
      }
    }
    cells.push(...releaseCells);
    return cells;
  };

  return (
    <section className="fp-blk">
      <div className="fp-blk-h">
        <h2>Заказы по направлениям</h2>
        <span className="sub">граммы, 2 знака</span>
        {ppAnnual && (
          <span
            className="fp-tag-annual"
            data-tip="Базисной версии нет: «План прошлый» = годовой ФП (annual_plan); месяцы без данных ГФП — пусто (В6)"
          >
            План прошлый — из годового
          </span>
        )}
        <span className="grow" />
        <button
          type="button"
          className="fp-fchip"
          aria-pressed={filters.pod}
          onClick={() => onFiltersChange({ ...filters, pod: !filters.pod })}
          data-tip="Показать строки «В тч подряд» — ЗаяУтвД: утверждённые заказы с видом договора «Д» (давальческое)"
        >
          Подряд
        </button>
        <button
          type="button"
          className="fp-fchip"
          aria-pressed={filters.silver}
          onClick={() => onFiltersChange({ ...filters, silver: !filters.silver })}
          data-tip={
            (filters.silver ? "Скрыть" : "Показать") +
            " серебро-группы направлений\nИтог направления — только золото, серебро — справочно"
          }
        >
          Серебро
        </button>
        {/* 038/П.5 (И.7): кнопка «Выпуск» — справа от «Серебро»; состояние
            видно по нажатой кнопке, надписи рядом нет. */}
        <button
          type="button"
          className="fp-fchip"
          aria-pressed={showRelease}
          onClick={() => onShowReleaseChange(!showRelease)}
          data-tip={TIPS.releaseToggle}
        >
          Выпуск
        </button>
      </div>
      <GridTable
        cols={cols}
        col1W={DIR_W}
        header={header}
        rowCount={lines.length}
        renderRow={(index) => renderLine(lines[index])}
        /* 031/П.7: итоговая строка направления — выделение (жирный + заливка);
           038/П.2: «ИТОГО (золото)» — как итог, «в т.ч. серебро» — справочно. */
        rowClassName={(i) => {
          const kind = lines[i].kind;
          return kind === "dirhead" ? "dirhead" : kind === "itogo" ? "sumrow" : kind === "subsum" ? "subsum" : undefined;
        }}
      />
    </section>
  );
}

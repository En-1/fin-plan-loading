// Блок А «Заказы по направлениям» (спека §3.2, ФД §7): двухуровневая шапка
// (верх — блоки полей 1 уровня, низ — месяцы), одномоментные ЗаяНеСогл/Остатки
// сразу после группы (объединённая ячейка на оба ряда), порядок блоков решения
// владельца и4: ЗаяНеСогл → План прошлый → ЗаяУтв → Коррект ручная (только
// незакрытые) → ЕщеЗаяв → План новый. «Коррект 1С» колонки НЕТ (решение 23.11).

import { type ReactNode } from "react";

import { fmt, fmtC, r2, releaseOrders, releaseOutput } from "./formulas";
import { addMonths, monthMeta, nextMonthInWindow } from "./months";
import type { ScreenModel } from "./model";
import type { OrdersRowInput, Vitrine } from "./formulas";
import { CellNum, CellText, cellCls } from "./Cells";
import { CUT_W, COL_W, DIR_W, GROUP_W, GridTable, INPUT_W, Th, type ColumnDef } from "./GridTable";
import { corrKey, type Drafts } from "./drafts";
import { CorrCell, type EditingCell } from "./InputCells";
import { CODE_TO_VITRINE, draftBase } from "./model";

const monthShort = (key: string): string => monthMeta(key).short;

const TIPS = {
  ns: "ЗаяНеСогл — факт несогласованных заказов, срез на дату слепка. Справочно (прогноз закрытия), в расчёт не входит",
  os: "Остатки к запуску — сумма за весь слепок, одной суммой (В9): назначение месяца отнесения — в блоке «Выпуск по группам»",
  rv: "Расчётный выпуск направления = (Запущено − Брак) + Остатки + ЕщеЗаяв за пересечение окна с базисом, без переносов (033/REQ-1)",
  dv: "Δвыпуска (033/REQ-2) = Расчётный выпуск − выпуск базиса за пересечение; базис воспроизводится вторым расчётом снимка, направление в базисе без строк — 0",
  dz: "Δзаказов (033/REQ-2) = Σ ПланНовый строк − Σ ПланНовый строк базиса за то же пересечение (воспроизведение базиса)",
  pp: "План прошлый — базис: оперативный план по прошлому ФП, выбранная версия",
  ppAnnual: "План прошлый — годовой ФП (базисной версии нет, В6); месяцы без данных ГФП — «—»",
  zu: "ЗаяУтв — факт утверждённых заказов из слепка",
  km: "Коррект ручная — абсолют в граммах, только по открытым месяцам. Клик по клетке — быстрый ввод, ⋯ или двойной клик — форма с основанием",
  ez: "ЕщеЗаяв = План прошлый − ЗаяУтв + Коррект ручная; первый открытый месяц: недобор последнего закрытого вливается (M0+M1). Может быть отрицательным (перезаказ)",
  pn: "План новый = ЗаяУтв + ЕщеЗаяв (баланс «Заказы»)",
};

export interface OrdersFilters {
  pod: boolean;
  silver: boolean;
}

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
  basisLabel: string;
  snapshotId: number | null;
  todayShort: string; // «19.11» — дата слепка для одномоментной колонки
  input: OrdersInputProps;
}

type Row =
  | { kind: "dirhead"; direction: string; rows: OrdersRowInput[] }
  | { kind: "group"; direction: string; row: OrdersRowInput; isSilver: boolean }
  | { kind: "davalka"; direction: string; rows: OrdersRowInput[] };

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

export function OrdersTable({
  model,
  vitrine,
  selected,
  locks,
  filters,
  onFiltersChange,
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
  /** Расчётный выпуск направления за пересечение — формула модуля
   *  (releaseOutput, 033/REQ-1: числа dirCalc — общий паритет с сервером). */
  const calcRelease = (direction: string): number | null =>
    releaseOutput(vitrine.dirCalc.get(direction), months, basisMonths);
  // 033/REQ-2: воспроизведение базиса (блок снимка) — ПВ/ПН базиса за
  // ПЕРЕСЕЧЕНИЕ по направлениям (КОД справочника → имя витрины);
  // направления в базисе нет — 0 («—» только про отсутствие блока).
  const repro = new Map<string, { pv: number; pn: number }>();
  for (const item of model.snapshot.basis_repro ?? []) {
    const dir = CODE_TO_VITRINE[item.direction_code] ?? item.direction_code;
    repro.set(dir, { pv: Number(item.pv), pn: Number(item.pn) });
  }
  /** Δвыпуска/Δзаказов направления за пересечение (033/REQ-2): без
   *  воспроизведения — null (пусто, как «Изм от» без базиса). */
  const deltaRelease = (direction: string): { dv: number | null; dz: number | null } =>
    repro.size === 0
      ? { dv: null, dz: null }
      : {
          dv: r2((calcRelease(direction) ?? 0) - (repro.get(direction)?.pv ?? 0)),
          dz: r2(
            releaseOrders(vitrine.rowCalc, direction, months, basisMonths) -
              (repro.get(direction)?.pn ?? 0),
          ),
        };
  // В6/П.5: ГФП-фолбэк — «План прошлый» из annual_plan (нет базисной версии):
  // тег в шапке блока + отличимый фон клеток + пометка месяцев без ГФП.
  const ppAnnual = model.ppFromAnnual;
  const ppTip = (v: number | null): string =>
    ppAnnual
      ? v == null
        ? "План прошлый — годовой ФП (базиса нет, В6); ГФП на месяц нет — пусто (—)"
        : "План прошлый — годовой ФП annual_plan (базиса нет, В6)"
      : `План прошлый (базис ${basisLabel})`;

  // Колонки: Направление | Группа | ЗаяНеСогл | Остатки | поля × месяцы (итерация 4:
  // тело идёт в порядке блоков шапки). Коррект ручная — только незакрытые месяцы.
  const cols: ColumnDef[] = [
    { key: "dir", w: DIR_W },
    { key: "group", w: GROUP_W },
    { key: "ns", w: CUT_W },
    { key: "os", w: CUT_W },
    { key: "rv", w: CUT_W },
    { key: "dv", w: CUT_W },
    { key: "dz", w: CUT_W },
  ];
  for (const f of ["pp", "zu", "km", "ez", "pn"] as const) {
    for (const mi of f === "km" ? openShown : shown) {
      cols.push({ key: `${f}-${mi}`, w: f === "km" ? INPUT_W : COL_W });
    }
  }

  // Строки: заголовок направления с итогом → золото-группы → серебро (фильтр) →
  // «В тч подряд» = ЗаяУтвД (фильтр). Итог направления включает скрытое серебро.
  const rows: Row[] = [];
  for (const direction of model.dirOrder) {
    const rowsOfDir = model.input.rows.filter((r) => r.direction === direction);
    if (!rowsOfDir.length) continue;
    const gold = rowsOfDir.filter((r) => model.groupMetal.get(r.group) !== "Серебро");
    const silver = rowsOfDir.filter((r) => model.groupMetal.get(r.group) === "Серебро");
    rows.push({ kind: "dirhead", direction, rows: rowsOfDir });
    for (const row of gold) rows.push({ kind: "group", direction, row, isSilver: false });
    if (filters.silver) {
      for (const row of silver) rows.push({ kind: "group", direction, row, isSilver: true });
    }
    const hasDavalka = rowsOfDir.some((r) =>
      months.some((m) => (r.months[m]?.zayaUtvD ?? 0) !== 0 || r.months[m]?.zayaUtvD != null),
    );
    if (filters.pod && hasDavalka) rows.push({ kind: "davalka", direction, rows: rowsOfDir });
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
    <Th key="h-rv" col={5} row="span2" className="span2 gsep" tip={TIPS.rv}>
      Расч. выпуск
      <span className="cutsub">за пересечение</span>
    </Th>,
    <Th key="h-dv" col={6} row="span2" className="span2" tip={TIPS.dv}>
      Δвып
      <span className="cutsub">за пересечение</span>
    </Th>,
    <Th key="h-dz" col={7} row="span2" className="span2" tip={TIPS.dz}>
      Δзак
      <span className="cutsub">за пересечение</span>
    </Th>,
  );
  let col = 8;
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
  const renderRow = (index: number): ReactNode => {
    const r = rows[index];
    const rc = (dir: string, group: string) => vitrine.rowCalc.get(`${dir}|${group}`)!;

    if (r.kind === "dirhead") {
      const all = r.rows;
      // 033/REQ-1: «Расчётный выпуск» — итог направления за пересечение.
      const rv = calcRelease(r.direction);
      // 033/REQ-2: Δвыпуска/Δзаказов того же направления (рядом с выпуском).
      const delta = deltaRelease(r.direction);
      const cells: ReactNode[] = [];
      let ns: number | null = null;
      let os = 0;
      let osHas = false;
      for (const row of all) {
        if (row.nesogl != null) ns = (ns ?? 0) + row.nesogl;
        for (const m of months) {
          const ost = row.months[m]?.ost;
          if (ost != null) {
            os += ost;
            osHas = true;
          }
        }
      }
      cells.push(
        <div key="d" className="fp-td l" style={{ gridColumn: "1 / span 2" }}>
          {r.direction}
        </div>,
        <div key="ns" className={cellCls("fp-td", "num", ns == null && "nullv")} data-tip="ЗаяНеСогл, сумма направления (вкл. скрытое серебро)">
          {fmt(ns)}
        </div>,
        <div key="os" className={cellCls("fp-td", "num", !osHas && "nullv")} data-tip="Остатки к запуску — Σ за весь слепок, сумма направления (вкл. скрытое серебро; В9)">
          {fmt(osHas ? os : null)}
        </div>,
        <div
          key="rv"
          className={cellCls("fp-td", "num", "c-calc", "gsep", rv == null && "nullv")}
          data-tip={TIPS.rv}
        >
          {fmt(rv)}
        </div>,
        <DeltaCell key="dv" v={delta.dv} tip={TIPS.dv} />,
        <DeltaCell key="dz" v={delta.dz} tip={TIPS.dz} />,
      );
      for (const f of ["pp", "zu", "km", "ez", "pn"] as const) {
        let first = true;
        for (const mi of f === "km" ? openShown : shown) {
          let v: number | null = null;
          let has = false;
          for (const row of all) {
            const c = rc(row.direction, row.group)[mi];
            if (f === "pp") v = (v ?? 0) + (c.pp ?? 0);
            if (f === "zu") v = (v ?? 0) + (c.zu ?? 0);
            if (f === "ez") v = (v ?? 0) + c.ez;
            if (f === "pn") v = (v ?? 0) + c.pn;
            if (f === "km" && c.km != null) {
              v = (v ?? 0) + c.km;
              has = true;
            }
          }
          if (f === "pp" || f === "zu" || f === "ez" || f === "pn") has = true;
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
                f === "pn" && (v ?? 0) < 0 && "neg",
              )}
              data-tip={
                f === "ez"
                  ? "ЕщеЗаяв = Σ строк направления (вкл. скрытое серебро)"
                  : f === "pn"
                    ? "План новый = ЗаяУтв + ЕщеЗаяв"
                    : f === "pp"
                      ? ppTip(v)
                      : f === "zu"
                        ? `Факт утверждённых заказов, слепок #${snapshotId}`
                        : "Коррект ручная, сумма направления"
              }
            >
              {/* 030/П.9 (backlog 205, решение 025 «вывод 0 знаков»): агрегат
                  «Коррект ручная» уровня направления — как клетки строк (fmtC),
                  сумма видимых клеток = показанный итог. */}
              {f === "km" ? fmtC(has ? v : null) : fmt(has ? v : null)}
            </div>,
          );
          first = false;
        }
      }
      return cells;
    }

    if (r.kind === "davalka") {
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
        <div key="rv" className="fp-td num gsep nullv">
          —
        </div>,
        <div key="dv" className="fp-td num nullv">
          —
        </div>,
        <div key="dz" className="fp-td num nullv">
          —
        </div>,
      ];
      for (const f of ["pp", "zu", "km", "ez", "pn"] as const) {
        let first = true;
        for (const mi of f === "km" ? openShown : shown) {
          let v: number | null = null;
          if (f === "zu") {
            for (const row of r.rows) v = (v ?? 0) + (row.months[months[mi]]?.zayaUtvD ?? 0);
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
      return cells;
    }

    // group row
    const row = r.row;
    const per = rc(row.direction, row.group);
    const isSilver = r.isSilver;
    const cells: ReactNode[] = [
      <CellText key="d" variant="l">
        {isSilver ? "" : row.direction}
      </CellText>,
      <CellText key="g" variant="l2">
        {model.groupName.get(row.group) ?? row.group}
        {isSilver && (
          <span className="fp-ag" data-tip="Серебро-группа: металл — производный группы (PQ); не входит в ИТОГО и балансы (В4)">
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
      <CellNum
        key="rv"
        v={null}
        sep
        tip="Расчётный выпуск — итог направления (строка заголовка), для строки группы — «—»"
      />,
      <CellNum
        key="dv"
        v={null}
        tip="Δвыпуска — итог направления (строка заголовка), для строки группы — «—»"
      />,
      <CellNum
        key="dz"
        v={null}
        tip="Δзаказов — итог направления (строка заголовка), для строки группы — «—»"
      />,
    ];
    for (const f of ["pp", "zu", "km", "ez", "pn"] as const) {
      let first = true;
      for (const mi of f === "km" ? openShown : shown) {
        const c = per[mi];
        if (f === "pp") {
          cells.push(
            <CellNum key={`pp-${mi}`} v={c.pp} sep={first} annual={ppAnnual} tip={ppTip(c.pp)} />);
        } else if (f === "zu") {
          cells.push(<CellNum key={`zu-${mi}`} v={c.zu} sep={first} tip={`Факт утверждённых заказов, слепок #${snapshotId}`} />);
        } else if (f === "km") {
          // 030/П.5 (Q4 закрыта решением «разрешить»): серебро-строки вводимы
          // как обычные; правило «серебро не входит в ИТОГО/балансы» не менялось.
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
          data-tip="Показать серебро-группы направления (металл — производный от группы; не входит в ИТОГО и балансы, В4)"
        >
          Серебро
        </button>
      </div>
      <GridTable
        cols={cols}
        col1W={DIR_W}
        header={header}
        rowCount={rows.length}
        renderRow={renderRow}
        /* 031/П.7: итоговая строка направления — выделение (жирный + заливка). */
        rowClassName={(i) => (rows[i].kind === "dirhead" ? "dirhead" : undefined)}
      />
    </section>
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

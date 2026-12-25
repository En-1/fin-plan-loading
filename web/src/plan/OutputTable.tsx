// Блок Б «Выпуск по группам» (спека §3.2): та же шапка и тот же фильтр месяцев;
// порядок полей (решение владельца и4): Остатки (одна колонка — Σ за весь слепок,
// месяц отнесения — выбор в шапке, по умолчанию первый открытый; В2/В10) →
// Запущено → Брак → ЕщеЗаяв → Перенос (ввод) → Плановый выпуск — формула читается
// слева направо по колонкам. Перенос из закрытого X доступен (Q10): замки закрывают
// корректировки заказов, не переносы.

import { type ReactNode } from "react";

import { fmt, pvChange, r2 } from "./formulas";
import { monthMeta } from "./months";
import type { ScreenModel } from "./model";
import type { Vitrine } from "./formulas";
import { CellNum, cellCls } from "./Cells";
import { COL_W, CUT_W, GridTable, GROUP_W_WIDE, INPUT_W, Th, type ColumnDef } from "./GridTable";
import { transferIsCancelled, type Drafts } from "./drafts";
import { TrfCell, type EditingCell } from "./InputCells";

const monthShort = (key: string): string => monthMeta(key).short;

const TIPS = {
  os: "Остатки к запуску — Σ за весь слепок, одной суммой (В9). Месяц отнесения (В2/В10): вся сумма входит в плановый выпуск и балансы только назначенного месяца; по умолчанию — первый открытый",
  zap: "Запущено в производственные планы (ФактПлан)",
  brak: "Брак запуска — рабочее значение: закрытый месяц = факт; месяц среза слепка = max(факт, фактЗапуск × %); будущий = 0",
  ez: "ЕщеЗаяв = План заказов − ЗаяУтв + Коррект ручная (агрегат строк группы)",
  tr: "Перенос объёма выпуска: клик по клетке — быстрый ввод итога (Enter — черновик, Esc — отмена); ⋯/двойной клик — редактор «База (⟲ — остаток заявки группы за месяц) ± Плановый запуск = итог»; масса X → X+1: в X минус, в X+1 плюс; минус = обратный перенос X+1 → X",
  pv: "Плановый выпуск = (Запущено − Брак) + Остатки (месяца отнесения) + ЕщеЗаяв − Перенос (= баланс «Выпуск»)",
  ip: "«Изм ПВ» (033/REQ-5) = ПВ текущий − «Итого»-строки базиса за пересечение (по образцу «Изм от»); базиса нет — пусто",
};

interface OutputTableProps {
  model: ScreenModel;
  vitrine: Vitrine;
  selected: number[];
  locks: boolean[];
  ostCut: number;
  onOstCutChange: (mi: number) => void;
  basisLabel: string;
  input: OutputInputProps;
}

/** Управляющие пропсы ввода таблицы выпуска (П.3): черновики + инлайн-клетка. */
export interface OutputInputProps {
  drafts: Drafts;
  editing: EditingCell | null;
  onTrfEdit: (key: { group: string; mi: number }) => void;
  onTrfCommit: (key: { group: string; mi: number }, v: number) => void;
  onInlineCancel: () => void;
  onTrfEditor: (key: { group: string; mi: number }) => void;
  onTrfRevert: (key: { group: string; mi: number }) => void;
}

export function OutputTable({
  model,
  vitrine,
  selected,
  locks,
  ostCut,
  onOstCutChange,
  basisLabel,
  input,
}: OutputTableProps) {
  const months = model.months;
  const shown = selected;
  const allGroups = [...model.goldGroups, ...model.silverGroups];
  // 033/REQ-5: пересечение окна с базисом (месяцы, где у базиса есть
  // плановые строки) и «Итого»-строки базиса по группе×месяцу (bp,
  // model.ts:145-150); месяца в bp нет — 0. Базис не выбран — пусто
  // (как «Изм от»), пересечения нет при выбранном — «—».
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

  const cols: ColumnDef[] = [
    { key: "group", w: GROUP_W_WIDE },
    { key: "os", w: CUT_W },
  ];
  for (const f of ["zap", "brak", "ez", "tr", "pv"] as const) {
    for (const mi of shown) {
      cols.push({ key: `${f}-${mi}`, w: f === "tr" ? INPUT_W : COL_W });
    }
  }
  cols.push({ key: "ip", w: CUT_W });

  const fieldTitles: Record<string, string> = {
    zap: "Запущено",
    brak: "Брак",
    ez: "ЕщеЗаяв",
    tr: "Перенос",
    pv: "Плановый выпуск",
  };

  const header: ReactNode[] = [
    <Th key="h-group" col={1} row="span2" className="h1 l" style={{ borderRight: "2px solid var(--fp-sep)" }}>
      Группа
    </Th>,
    <Th key="h-os" col={2} row="span2" className="span2" tip={TIPS.os}>
      Остатки
      <span className="cutsub">
        отнесение:{" "}
        <select
          className="thsel"
          aria-label="Месяц отнесения остатков"
          value={ostCut}
          onChange={(e) => onOstCutChange(Number(e.target.value))}
        >
          {months.map((m, i) => (
            <option key={m} value={i}>
              {monthShort(m)}
            </option>
          ))}
        </select>
      </span>
    </Th>,
  ];
  for (const f of ["zap", "brak", "ez", "tr", "pv"] as const) {
    const n = shown.length;
    if (n === 0) continue;
    header.push(
      <Th
        key={`h-${f}`}
        col={cols.findIndex((c) => c.key === `${f}-${shown[0]}`) + 1}
        span={n}
        row="r1"
        className="mh gsep"
        tip={TIPS[f]}
      >
        {fieldTitles[f]}
      </Th>,
    );
  }
  for (const f of ["zap", "brak", "ez", "tr", "pv"] as const) {
    let first = true;
    for (const mi of shown) {
      header.push(
        <Th
          key={`hm-${f}-${mi}`}
          col={cols.findIndex((c) => c.key === `${f}-${mi}`) + 1}
          row="r2"
          className={cellCls(locks[mi] || f === "tr" ? "mo" : "mc", first && "gsep")}
          tip={
            f === "tr" && !locks[mi]
              ? "Перенос из этого месяца доступен и при закрытом (замки закрывают корректировки заказов, не переносы)"
              : locks[mi]
                ? "Месяц открыт"
                : "Месяц закрыт"
          }
        >
          {monthShort(months[mi])}
        </Th>,
      );
      first = false;
    }
  }
  // 033/REQ-5: «Изм ПВ» — итоговая колонка за пересечение (не по месяцам).
  header.push(
    <Th
      key="h-ip"
      col={cols.findIndex((c) => c.key === "ip") + 1}
      row="span2"
      className="span2"
      tip={TIPS.ip}
    >
      Изм ПВ
      <span className="cutsub">за пересечение</span>
    </Th>,
  );

  const renderRow = (index: number): ReactNode => {
    // Последняя строка — Итого (чистая, итерация 4).
    if (index === allGroups.length) {
      const cells: ReactNode[] = [
        <div key="g" className="fp-td l rsep" data-tip="Итого — только золото-группы">
          Итого
        </div>,
      ];
      let ost = 0;
      let ostHas = false;
      for (const g of model.goldGroups) {
        const v = vitrine.groups.get(g)?.[0]?.ostTotal;
        if (v != null) {
          ost += v;
          ostHas = true;
        }
      }
      cells.push(
        <div key="os" className={cellCls("fp-td", "num", !ostHas && "nullv")}>
          {fmt(ostHas ? ost : null)}
        </div>,
      );
      for (const f of ["zap", "brak", "ez", "tr", "pv"] as const) {
        let first = true;
        for (const mi of shown) {
          let v: number | null = 0;
          let has = f !== "tr";
          for (const g of model.goldGroups) {
            const c = vitrine.groups.get(g)![mi];
            if (f === "zap") v += c.zap ?? 0;
            if (f === "brak") v += c.brak;
            if (f === "ez") v += c.ez;
            if (f === "tr") {
              v += c.tr;
              has = has || c.tr !== 0;
            }
            if (f === "pv") v += c.pv;
          }
          cells.push(
            <div
              key={`${f}-${mi}`}
              className={cellCls("fp-td", "num", first && "gsep", f === "ez" && "c-calc", f === "pv" && "c-calc", f === "pv" && (v ?? 0) < 0 && "neg")}
              data-tip={f === "pv" ? "ПВ = (Запущено − Брак) + Остатки + ЕщеЗаяв − Перенос" : f === "ez" ? "ЕщеЗаяв = Σ строк группы" : undefined}
            >
              {fmt(has ? v : null)}
            </div>,
          );
          first = false;
        }
      }
      // 033/REQ-5: «Итого» — по золотым группам (как ПВ-итог строки).
      {
        let ip: number | null = null;
        if (basisMonths.size > 0) {
          let sum = 0;
          for (const g of model.goldGroups) {
            const per = vitrine.groups.get(g);
            const bp = bpMap(g);
            for (let mi = 0; mi < months.length; mi++) {
              if (!basisMonths.has(months[mi])) continue;
              const d = per?.[mi];
              if (d) sum += d.pv;
              sum -= bp.get(months[mi]) ?? 0;
            }
          }
          ip = r2(sum);
        }
        cells.push(<IpCell key="ip" v={ip} show={hasBasis} />);
      }
      return cells;
    }

    const group = allGroups[index];
    const name = model.groupName.get(group) ?? group;
    const isSilver = model.groupMetal.get(group) === "Серебро";
    const g = vitrine.groups.get(group)!;

    const cells: ReactNode[] = [
      <div key="g" className="fp-td l rsep">
        {name}
        {isSilver && (
          <span className="fp-ag" data-tip="Серебро-группа (металл — производный имени, PQ); не входит в ИТОГО и балансы (В4)">
            Ag
          </span>
        )}
      </div>,
      <CellNum
        key="os"
        v={g[0]?.ostTotal ?? null}
        tip={(g[0]?.ostTotal ?? null) == null ? "Остатков нет (—)" : `Остатки к запуску — Σ за весь слепок; отнесены к ${monthShort(months[ostCut])}: входят в плановый выпуск только этого месяца (В2)`}
      />,
    ];
    for (const f of ["zap", "brak", "ez", "tr", "pv"] as const) {
      let first = true;
      for (const mi of shown) {
        const c = g[mi];
        if (f === "zap") {
          cells.push(<CellNum key={`zap-${mi}`} v={c.zap} sep={first} tip="Запущено в производственные планы (ФактПлан)" />);
        } else if (f === "brak") {
          // 033/REQ-4: клетка — РАБОЧЕЕ значение; тултип «факт X · прогноз Y»
          // (состав — при месяце as_of обе части, прогноз = фактЗапуск × %АГ).
          const brakTip =
            c.brakForecast != null
              ? `Брак запуска — рабочее: факт ${fmt(c.brakFact)} · прогноз ${fmt(c.brakForecast)} (max)`
              : c.brakFact != null
                ? `Брак запуска — факт: ${fmt(c.brakFact)}`
                : "Брак запуска: факта нет, рабочее значение 0";
          cells.push(<CellNum key={`brak-${mi}`} v={c.brak} sep={first} tip={brakTip} />);
        } else if (f === "ez") {
          cells.push(
            <CellNum
              key={`ez-${mi}`}
              v={c.ez}
              calc
              neg={c.ez < 0}
              sep={first}
              tip={locks[mi] ? "ЕщеЗаяв группы = Σ ЕщеЗаяв строк группы" : "Месяц закрыт: ЕщеЗаяв = 0 (месяц материализован)"}
            />,
          );
        } else if (f === "tr") {
          // 030/П.5 (Q4 закрыта решением «разрешить»): перенос по серебро-группам
          // разрешён (как в живой форме); итоги/балансы — по-прежнему золото.
          {
            const month = months[mi];
            const key = { group, mi };
            const isEditing =
              input.editing?.kind === "trf" && input.editing.group === group && input.editing.mi === mi;
            const outDraft =
              input.drafts.transfers.find((t) => t.group === group && t.from === month) ?? null;
            const touching = input.drafts.transfers.filter(
              (t) => t.group === group && (t.from === month || t.to === month),
            );
            const savedActive = model.savedManual.transfers.some(
              (t) =>
                t.group === group &&
                (t.from === month || t.to === month) &&
                !transferIsCancelled(input.drafts, t.group, t.from, t.to) &&
                !input.drafts.transfers.some(
                  (dt) => dt.group === t.group && dt.from === t.from && dt.to === t.to,
                ),
            );
            cells.push(
              <TrfCell
                key={`tr-${mi}`}
                sep={first}
                editing={isEditing}
                tr={c.tr}
                outDraft={outDraft}
                draftsTouching={touching}
                savedActive={savedActive}
                ariaLabel={`Перенос, группа ${name}, ${monthMeta(month).label}, ${fmt(c.tr)}`}
                tip={trCellTip(month, c.tr, group, model, outDraft)}
                onEdit={() => input.onTrfEdit(key)}
                onCommit={(v) => input.onTrfCommit(key, v)}
                onCancel={input.onInlineCancel}
                onOpenEditor={() => input.onTrfEditor(key)}
                onRevert={() => input.onTrfRevert(key)}
              />,
            );
          }
        } else {
          cells.push(
            <CellNum
              key={`pv-${mi}`}
              v={c.pv}
              calc
              neg={c.pv < 0}
              sep={first}
              tip={`ПВ = ${fmt(c.zmb)} + Остатки ${fmt(c.ostIn)}${c.ostIn ? ` (отнесение ${monthShort(months[ostCut])})` : ""} + ${fmt(c.ez)} ${c.tr >= 0 ? "+" : "−"} ${fmt(Math.abs(c.tr))} (базис ${basisLabel})`}
            />,
          );
        }
        first = false;
      }
    }
    // 033/REQ-5: «Изм ПВ» строки — ПВ группы − «Итого»-строки базиса
    // за пересечение (pvChange, formulas.ts — паритет).
    {
      const ip = pvChange(vitrine.groups.get(group), bpMap(group), months, basisMonths);
      cells.push(<IpCell key="ip" v={ip} show={hasBasis} />);
    }
    return cells;
  };

  return (
    <section className="fp-blk">
      <div className="fp-blk-h">
        <h2>Выпуск по группам</h2>
        <span className="sub">граммы, 2 знака · агрегат по направлениям</span>
        <span className="grow" />
      </div>
      <GridTable
        cols={cols}
        col1W={GROUP_W_WIDE}
        header={header}
        rowCount={allGroups.length + 1}
        renderRow={renderRow}
        /* 031/П.7: Итого (последняя строка) — выделение (жирный + заливка). */
        rowClassName={(i) => (i === allGroups.length ? "sumrow" : undefined)}
      />
    </section>
  );
}

/** Тултип клетки «Перенос»: итог и состав (база ± запуск черновика либо сохранённого).
 *  033/REQ-7д: одна фраза о смысле — итог и состав; инструкция ввода убрана.
 *  038/П.7: исходящий черновик в клетке — подсказка «0 — снять черновик». */
function trCellTip(
  month: string,
  tr: number,
  group: string,
  model: ScreenModel,
  outDraft: { comp?: string } | null,
): string {
  const comp =
    outDraft?.comp ??
    model.savedManual.transfers.find((t) => t.group === group && t.from === month)?.comp;
  return `Итог ${fmt(tr)} г${comp ? ` · состав: ${comp}` : ""}${outDraft ? " · 0 — снять черновик" : ""}`;
}

/** Клетка «Изм ПВ» (033/REQ-5, паттерн izd): цвет по знаку, жирная;
 *  show=false (базиса нет) — пусто; show=true и null — «—» (nullv). */
function IpCell({ v, show }: { v: number | null; show: boolean }): ReactNode {
  return (
    <div
      className={cellCls("fp-td", "num", "c-calc", show && v == null && "nullv")}
      style={{ color: v != null && v < 0 ? "var(--fp-danger)" : "var(--fp-ok)", fontWeight: 600 }}
      data-tip={TIPS.ip}
    >
      {show ? fmt(v) : ""}
    </div>
  );
}

// Стр. 2 «Сравнение итогов» — единая таблица (решение 23.11): строки — группы,
// после золото-групп строка ИТОГО (только золото, чистая), затем серебро;
// шапка: верх — МЕСЯЦ (блок 1 уровня), второй — поля (Год ФП · Оперативный ФП ·
// Изм от Года · Изм от «дата»); комментарий — тултип на «Изм от "дата"» (не поле).
// В7/П.6: «Оперативный ФП» = ИТОГО планового выпуска текущего расчёта — живое
// число, то же, что Итого «Выпуска по группам» (изменения черновиков видны сразу).
// Тултипы — строки изменений по направлениям (заявки) и переносы выпуска с
// комментарием, числа в кг (итерация 7): без служебной подписи внутри тултипа.

import { type ReactNode } from "react";

import { cmpTipData, fmt, kgC, r2, type ManualInputs, type Vitrine } from "./formulas";
import { monthMeta } from "./months";
import type { ScreenModel } from "./model";
import { cellCls } from "./Cells";
import { GridTable, GROUP_W_WIDE, Th, type ColumnDef } from "./GridTable";
import { JsTip, type JsTipAnchorProps } from "./JsTip";

const monthShort = (key: string): string => monthMeta(key).short;

const FIELD_W = { god: 112, oper: 112, izg: 104, izd: 126 } as const;
const FIELDS = ["god", "oper", "izg", "izd"] as const;

const TIPS = {
  god: "Год ФП — план с plan_kind «годовой»",
  oper: "Оперативный ФП — ИТОГО планового выпуска текущего расчёта: живое число, то же, что Итого «Выпуска по группам» (В7)",
  izg: "Изм от Года = Оперативный − Год",
  izd: "Изм от «даты» = срез заявок на дату − Оперативный. Наведи — строки: изменения по направлениям (заявки) и переносы, кг, только с комментарием",
};

interface CmpTableProps {
  model: ScreenModel;
  vitrine: Vitrine;
  selected: number[];
  manual: ManualInputs; // действующие входы (снимок + черновики) — для строк тултипов
  /** В8/П.7: as_of базисной версии («05.11»); пусто — базиса нет (ГФП-фолбэк). */
  basisAsOfShort: string;
}

/** Строки тултипа «Изм от "дата"» (итерация 7 — состав итерации 5 п.(а)–(б)):
 *  только сами строки, без служебной подписи-пояснения. */
function tipLines(
  manual: ManualInputs,
  group: string | null,
  goldGroups: string[],
  month: string,
): string {
  const data = cmpTipData(manual, group, group == null ? goldGroups : [group], month);
  const lines: string[] = [];
  for (const c of data.claims) {
    lines.push(`${kgC(c.sum)} ${c.dir} (${c.basis})`);
  }
  for (const t of data.transfers) {
    lines.push(`${kgC(t.sign * t.mass)} Перенос (${t.basis})`);
  }
  return lines.join("\n");
}

export function CmpTable({ model, vitrine, selected, manual, basisAsOfShort }: CmpTableProps) {
  const months = model.months;
  const shown = selected;
  const gold = model.goldGroups;
  const silver = model.silverGroups;
  // В8/П.7: дата в заголовке — as_of базисной версии; базиса нет — поле без даты
  const izdTitle = basisAsOfShort ? `Изм от «${basisAsOfShort}»` : "Изм от";
  const fieldTitles: Record<(typeof FIELDS)[number], string> = {
    god: "Год ФП",
    oper: "Оперативный ФП",
    izg: "Изм от Года",
    izd: izdTitle,
  };

  const cols: ColumnDef[] = [{ key: "group", w: GROUP_W_WIDE }];
  for (const mi of shown) {
    for (const f of FIELDS) {
      cols.push({ key: `${f}-${mi}`, w: FIELD_W[f] });
    }
  }

  const header: ReactNode[] = [
    <Th key="h-group" col={1} row="span2" className="h1 l" style={{ borderRight: "2px solid var(--fp-sep)" }}>
      Группа
    </Th>,
  ];
  shown.forEach((mi, j) => {
    header.push(
      <Th
        key={`hm-${mi}`}
        col={cols.findIndex((c) => c.key === `god-${mi}`) + 1}
        span={FIELDS.length}
        row="r1"
        className={cellCls("mh", j > 0 && "gsep")}
      >
        {monthShort(months[mi])}
      </Th>,
    );
  });
  shown.forEach((mi, j) => {
    FIELDS.forEach((f, k) => {
      header.push(
        <Th
          key={`hf-${f}-${mi}`}
          col={cols.findIndex((c) => c.key === `${f}-${mi}`) + 1}
          row="r2"
          className={cellCls(k > 0 || j > 0 ? "gsep" : "")}
          tip={TIPS[f]}
        >
          {fieldTitles[f]}
        </Th>,
      );
    });
  });

  const rowCount = gold.length + 1 + silver.length;

  const renderRow = (index: number): ReactNode => {
    const isItogo = index === gold.length;
    const group = isItogo ? null : index < gold.length ? gold[index] : silver[index - gold.length - 1];
    const name = group ? (model.groupName.get(group) ?? group) : "ИТОГО";
    const isSilver = group != null && model.groupMetal.get(group) === "Серебро";

    const cells: ReactNode[] = [
      <div key="g" className="fp-td l rsep">
        {name}
        {isSilver && (
          <span className="fp-ag" data-tip="Серебро-группа (не входит в ИТОГО)">
            Ag
          </span>
        )}
      </div>,
    ];
    shown.forEach((mi, j) => {
      const month = months[mi];
      let god: number | null = null;
      let oper = 0;
      let pz = 0;
      const universe = group == null ? gold : [group];
      for (const g of universe) {
        const c = vitrine.groups.get(g)?.[mi];
        if (c) {
          if (c.god != null) {
            god = (god ?? 0) + c.god;
          }
          // В7/П.6: «Оперативный ФП» = плановый выпуск живого расчёта (то же
          // число, что Итого «Выпуска по группам»; ИТОГО — только золото).
          oper += c.pv;
          pz += c.pz;
        }
      }
      const izg = god != null ? r2(oper - god) : null;
      const izd = r2(pz - oper);
      const lines = tipLines(manual, group, gold, month);
      const noLinesTip =
        group == null
          ? "Изменения по направлениям и переносы с комментарием — нет"
          : `${izdTitle} = срез заявок − Оперативный. Изменений с комментарием нет`;
      const izdCell = (p: Partial<JsTipAnchorProps> = {}) => (
        <div
          className={cellCls("fp-td", "num", "gsep")}
          style={{ color: izd < 0 ? "var(--fp-danger)" : "var(--fp-ok)", fontWeight: 600 }}
          tabIndex={0}
          aria-label={`${izdTitle}${
            lines ? `: ${lines.replace(/\n/g, "; ")}` : " — изменений с комментарием нет"
          }`}
          data-tip={lines ? undefined : noLinesTip}
          {...p}
        >
          {fmt(izd)}
          {lines ? " ◆" : ""}
        </div>
      );
      cells.push(
        <div
          key={`god-${mi}`}
          className={cellCls("fp-td", "num", j > 0 && "gsep", god == null && "nullv")}
          data-tip={god != null ? TIPS.god : "Год ФП на месяц отсутствует (—)"}
        >
          {fmt(god)}
        </div>,
        <div key={`oper-${mi}`} className="fp-td num gsep" data-tip={TIPS.oper}>
          {fmt(oper)}
        </div>,
        <div
          key={`izg-${mi}`}
          className={cellCls("fp-td", "num", "gsep", izg == null && "nullv")}
          style={izg != null ? { color: izg < 0 ? "var(--fp-danger)" : "var(--fp-ok)", fontWeight: 600 } : undefined}
          data-tip={TIPS.izg}
        >
          {fmt(izg)}
        </div>,
        lines ? (
          <JsTip key={`izd-${mi}`} content={<div className="fp-jt-lines">{lines}</div>}>
            {(p) => izdCell(p)}
          </JsTip>
        ) : (
          izdCell()
        ),
      );
    });
    return cells;
  };

  return (
    <section className="fp-blk">
      <div className="fp-blk-h">
        <h2>Сравнение итогов</h2>
        <span className="sub">аналитические группы · месяцы × поля · граммы, 2 знака</span>
        <span className="grow" />
      </div>
      <GridTable cols={cols} col1W={GROUP_W_WIDE} header={header} rowCount={rowCount} renderRow={renderRow} />
      <div className="fp-reserved">⌛ Расчёт плановых остатков — зарезервировано ФД §7 (не входит в этап)</div>
    </section>
  );
}

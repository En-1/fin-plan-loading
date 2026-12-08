// Общая геометрия таблиц витрины: единая CSS-grid сетка колонок у шапки и строк
// («верхний ряд строго по колонкам тела», итерация 4 спеки 023), sticky оба ряда
// шапки и левая колонка, лестница z-index (см. screen.css), виртуализация строк
// (@tanstack/react-virtual — 240+ строк, сценарий «×5»). Заголовок поля блока
// месяцев занимает ВЕСЬ блок (span, П.8): центрирован по своим колонкам,
// подсказка — по наведению на сам заголовок (без маркера «(i)», В8/решение 2.3).

import { useVirtualizer } from "@tanstack/react-virtual";
import { type ReactNode, useRef } from "react";

export const ROW_H = 36;
export const HEADER_H = 52; // два ряда шапки по 26px
export const COL_W = 92; // месяц-колонка чтения
export const INPUT_W = 104; // колонка ввода (Коррект ручная / Перенос)
export const CUT_W = 118; // одномоментная колонка (ЗаяНеСогл / Остатки)
export const DIR_W = 170; // закреплённая «Направление»
export const GROUP_W = 210; // закреплённая «Группа»
export const GROUP_W_WIDE = 340; // единая закреплённая колонка «Группа» (блок Б / стр. 2)

export interface ColumnDef {
  key: string;
  w: number;
}

/** grid-template-columns по определениям колонок. */
export function gridTemplate(cols: ColumnDef[]): string {
  return cols.map((c) => `${c.w}px`).join(" ");
}

interface GridTableProps {
  cols: ColumnDef[];
  /** Ширина первой (закреплённой) колонки — для sticky-left второй. */
  col1W: number;
  /** Ячейки шапки: явное размещение (grid-column/grid-row) — включая rowspan-2. */
  header: ReactNode;
  /** Число строк тела (виртуализуются). */
  rowCount: number;
  renderRow: (index: number) => ReactNode;
  /** Класс строки тела (031/П.7: итоговые строки — dirhead/sumrow: жирный
   *  шрифт и заливка; правила в screen.css, проводит вызывающий по индексу). */
  rowClassName?: (index: number) => string | undefined;
  /** Максимальная высота контейнера; по умолчанию 64vh (прототип). */
  maxHeight?: string;
}

/** Контейнер с собственной прокруткой: шапка sticky (top), левая колонка sticky (left). */
export function GridTable({
  cols,
  col1W,
  header,
  rowCount,
  renderRow,
  rowClassName,
  maxHeight,
}: GridTableProps) {
  const scrollRef = useRef<HTMLDivElement>(null);
  const virtualizer = useVirtualizer({
    count: rowCount,
    getScrollElement: () => scrollRef.current,
    estimateSize: () => ROW_H,
    overscan: 12,
  });
  const template = gridTemplate(cols);
  const rows = virtualizer.getVirtualItems();

  return (
    <div className="fp-tw" ref={scrollRef} style={{ maxHeight: maxHeight ?? "64vh" }}>
      <div
        className="fp-table"
        style={
          {
            "--fp-col1-w": `${col1W}px`,
            gridTemplateColumns: template,
          } as React.CSSProperties
        }
      >
        <div className="fp-thead" style={{ gridTemplateColumns: template }}>
          {header}
        </div>
        <div className="fp-tbody" style={{ height: virtualizer.getTotalSize() }}>
          {rows.map((vr) => (
            <div
              key={vr.key}
              className={["fp-tr", rowClassName?.(vr.index)].filter(Boolean).join(" ")}
              style={{ top: vr.start, gridTemplateColumns: template }}
            >
              {renderRow(vr.index)}
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

/** Ячейка шапки: явное размещение в сетке. */
export function Th({
  col,
  row,
  span,
  className,
  style,
  children,
  tip,
  ...rest
}: {
  col: number; // 1-based grid column
  /** Число колонок блока (заголовок поля центрируется по своему блоку, П.8). */
  span?: number;
  row: "r1" | "r2" | "span2";
  className?: string;
  style?: React.CSSProperties;
  children?: ReactNode;
  tip?: string;
} & Omit<React.HTMLAttributes<HTMLDivElement>, "style" | "children" | "className">) {
  const rowSpan = row === "span2" ? "1 / span 2" : row === "r1" ? "1" : "2";
  return (
    <div
      className={`fp-th ${row} ${className ?? ""}`}
      style={{ gridColumn: span && span > 1 ? `${col} / span ${span}` : col, gridRow: rowSpan, ...style }}
      data-tip={tip}
      {...rest}
    >
      {children}
    </div>
  );
}


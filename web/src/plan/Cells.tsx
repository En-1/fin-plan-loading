// Клетки витрины: значение / NULL «—» / расчёт / отрицательное (спека §7
// CellRead/CellCalc). Тултип — data-tip (CSS, hover + focus-visible — WCAG).

import { type ReactNode } from "react";

import { fmt } from "./formulas";

export function cellCls(...parts: (string | false | null | undefined)[]): string {
  return parts.filter(Boolean).join(" ");
}

/** Клетка-значение: факт/справка — «—» для NULL, честный 0,00. */
export function CellNum({
  v,
  calc,
  neg,
  tip,
  sep,
  locked,
  strong,
  annual,
}: {
  v: number | null;
  calc?: boolean;
  neg?: boolean;
  tip?: string;
  sep?: boolean;
  locked?: boolean;
  strong?: boolean;
  /** В6/П.5: отличимый фон клеток «План прошлый» при ГФП-фолбэке. */
  annual?: boolean;
}) {
  const text = fmt(v);
  return (
    <div
      className={cellCls(
        "fp-td",
        "num",
        calc && "c-calc",
        neg && v != null && "neg",
        v == null && "nullv",
        sep && "gsep",
        locked && "locked",
        annual && "annual",
      )}
      data-tip={tip}
      title={undefined}
    >
      {strong ? <b>{text}</b> : text}
    </div>
  );
}

/** Закреплённая текстовая клетка (Направление/Группа). */
export function CellText({
  children,
  variant,
  sep,
  tip,
}: {
  children: ReactNode;
  variant?: "l" | "l2";
  sep?: boolean;
  tip?: string;
}) {
  return (
    <div className={cellCls("fp-td", variant, sep && "gsep")} data-tip={tip}>
      {children}
    </div>
  );
}

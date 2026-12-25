// Суммы строк и блок «Выпуск» таблицы «Заказы по направлениям» (038/П.1, П.2) —
// ЧИСТЫЙ модуль: один расчёт для экрана (OrdersTable) и выгрузки (exportExcel),
// «Excel — те же числа» держится по построению. Без DOM и API — node:test.
//
// Правило итога (решение владельца 24.12, И.9): итог направления, строка
// «ИТОГО» и все их поля считаются ТОЛЬКО по золотым строкам при любом положении
// «Подряд / Серебро»; серебро — своими строками и справочной строкой
// «в т.ч. серебро». Классификатор металла один — `isGoldGroup` модели
// (`vitrine.gold` — тот же набор для формул).
//
// Блок «Выпуск» (П.1): «Расч. выпуск», Δвып, Δзак — по паре «направление ×
// группа»: текущая сторона минус те же величины базиса, воспроизведённого
// сервером от своих операндов (`basis_repro` — итоги направлений, только
// золото; `basis_repro_pairs` — разрез пар, серебро справочно).

import type { ReleasePlanSnapshot } from "../api";
import {
  directionTotals,
  r2,
  type MonthKey,
  type OrdersRowInput,
  type RowMonthCalc,
  type Vitrine,
} from "./formulas.ts";
import { CODE_TO_VITRINE, isGoldGroup, type ScreenModel } from "./model.ts";

export interface OrdersFilters {
  pod: boolean;
  silver: boolean;
}

/** Суммы набора строк по полям таблицы заказов (месяцы — показанные). */
export interface RowsTotals {
  /** ЗяНеСогл; null — ни у одной строки нет. */
  ns: number | null;
  /** Остатки — Σ за весь слепок; null — ни у одной строки нет. */
  os: number | null;
  /** «План прошлый» по показанным месяцам (0, если строк без плана нет). */
  pp: number[];
  zu: number[];
  /** «Коррект ручная» по показанным ОТКРЫТЫМ месяцам; null — не задано ни у одной строки. */
  km: (number | null)[];
  ez: number[];
  pn: number[];
}

function sumField(
  vitrine: Vitrine,
  rows: OrdersRowInput[],
  shown: number[],
  pick: (calc: RowMonthCalc) => number | null,
): number | null {
  let total: number | null = null;
  for (const row of rows) {
    const per = vitrine.rowCalc.get(`${row.direction}|${row.group}`);
    if (per == null) continue;
    for (const mi of shown) {
      const value = pick(per[mi]);
      if (value != null) total = (total ?? 0) + value;
    }
  }
  return total;
}

/** Итог набора строк по всем полям (направление — золотые строки, «в т.ч. серебро», ИТОГО). */
export function rowsTotals(
  vitrine: Vitrine,
  rows: OrdersRowInput[],
  months: MonthKey[],
  shown: number[],
  openShown: number[],
): RowsTotals {
  let ns: number | null = null;
  let os: number | null = null;
  for (const row of rows) {
    if (row.nesogl != null) ns = (ns ?? 0) + row.nesogl;
    for (const month of months) {
      const value = row.months[month]?.ost;
      if (value != null) os = (os ?? 0) + value;
    }
  }
  const numbers = (indices: number[], pick: (calc: RowMonthCalc) => number | null): number[] =>
    indices.map((mi) => r2(sumField(vitrine, rows, [mi], pick) ?? 0));
  return {
    ns: ns == null ? null : r2(ns),
    os: os == null ? null : r2(os),
    pp: numbers(shown, (c) => c.pp),
    zu: numbers(shown, (c) => c.zu),
    km: openShown.map((mi) => {
      const total = sumField(vitrine, rows, [mi], (c) => c.km);
      return total == null ? null : r2(total);
    }),
    ez: numbers(shown, (c) => c.ez),
    pn: numbers(shown, (c) => c.pn),
  };
}

/** Есть ли в наборе строк ЗаяУтвД (строка «В тч подряд», фильтр «Подряд»). */
export function hasPodRows(rows: OrdersRowInput[], months: MonthKey[]): boolean {
  return rows.some((row) =>
    months.some((month) => {
      const value = row.months[month]?.zayaUtvD;
      return value != null && value !== 0;
    }),
  );
}

export type OrdersLine =
  /** Заголовок направления с итогом — ТОЛЬКО золотые строки. */
  | { kind: "dirhead"; direction: string; rows: OrdersRowInput[] }
  | { kind: "group"; direction: string; row: OrdersRowInput; isSilver: boolean }
  /** «в т.ч. серебро» — справочный итог серебро-строк (направления или всех). */
  | { kind: "subsum"; direction: string | null; rows: OrdersRowInput[] }
  | { kind: "davalka"; direction: string; rows: OrdersRowInput[] }
  /** «ИТОГО (золото)» — Σ золотых строк всех направлений. */
  | { kind: "itogo"; rows: OrdersRowInput[] };

/**
 * Строки таблицы заказов по фильтрам «Подряд / Серебро» (П.2, П.5 прототипа):
 * заголовок направления (итог — золото при любом фильтре) → золотые строки →
 * серебро-строки (фильтр) → «в т.ч. серебро» под ними → «В тч подряд» (фильтр,
 * справочно) — и после всех направлений «ИТОГО (золото)» + «в т.ч. серебро».
 * Порядок направлений и строк внутри — канон модели.
 */
export function buildOrdersLines(
  model: Pick<ScreenModel, "dirOrder" | "input" | "groupMetal">,
  months: MonthKey[],
  filters: OrdersFilters,
): OrdersLine[] {
  const lines: OrdersLine[] = [];
  const allGold: OrdersRowInput[] = [];
  const allSilver: OrdersRowInput[] = [];
  for (const direction of model.dirOrder) {
    const rowsOfDir = model.input.rows.filter((row) => row.direction === direction);
    if (!rowsOfDir.length) continue;
    const gold = rowsOfDir.filter((row) => isGoldGroup(model, row.group));
    const silver = rowsOfDir.filter((row) => !isGoldGroup(model, row.group));
    lines.push({ kind: "dirhead", direction, rows: gold });
    for (const row of gold) lines.push({ kind: "group", direction, row, isSilver: false });
    allGold.push(...gold);
    if (filters.silver && silver.length > 0) {
      for (const row of silver) lines.push({ kind: "group", direction, row, isSilver: true });
      lines.push({ kind: "subsum", direction, rows: silver });
    }
    allSilver.push(...silver);
    if (filters.pod && hasPodRows(rowsOfDir, months)) {
      lines.push({ kind: "davalka", direction, rows: rowsOfDir });
    }
  }
  lines.push({ kind: "itogo", rows: allGold });
  if (filters.silver && allSilver.length > 0) lines.push({ kind: "subsum", direction: null, rows: allSilver });
  return lines;
}

// ─── Блок «Выпуск»: текущая сторона − воспроизведение базиса (038/П.1, П.2) ────────

/** Воспроизведение базиса из снимка: итоги направлений (золото) и разрез пар. */
export interface ReproIndex {
  /** 0 — блока нет (basis_repro null): Δ на экране пусты, как «Изм от» без базиса. */
  size: number;
  /** rv — серверный pv («Расчётный выпуск» базиса), pn — Σ ПланНовый. */
  directions: Map<string, Sums>;
  /** key `direction|group` (имя витрины × код группы). */
  pairs: Map<string, Sums>;
}

export function readRepro(snapshot: ReleasePlanSnapshot): ReproIndex {
  const directions = new Map<string, Sums>();
  const pairs = new Map<string, Sums>();
  for (const item of snapshot.basis_repro ?? []) {
    const name = CODE_TO_VITRINE[item.direction_code] ?? item.direction_code;
    directions.set(name, { rv: Number(item.pv), pn: Number(item.pn) });
  }
  for (const item of snapshot.basis_repro_pairs ?? []) {
    const name = CODE_TO_VITRINE[item.direction_code] ?? item.direction_code;
    pairs.set(`${name}|${item.analytic_group_code}`, { rv: Number(item.pv), pn: Number(item.pn) });
  }
  return { size: directions.size, directions, pairs };
}

export interface ReleaseCell {
  /** «Расч. выпуск» текущей стороны; null — пересечения нет («—»). */
  rv: number | null;
  /** Δвып / Δзак — от воспроизведения базиса; null — блока нет (клетка пуста). */
  dv: number | null;
  dz: number | null;
}

/** «Расчётный выпуск» и Σ ПланНовый одной стороны. */
export interface Sums {
  rv: number;
  pn: number;
}

const EMPTY: Sums = { rv: 0, pn: 0 };

function add(a: Sums, b: Sums): Sums {
  return { rv: a.rv + b.rv, pn: a.pn + b.pn };
}

function toCell(cur: Sums | null, base: Sums | null, repro: ReproIndex): ReleaseCell {
  if (cur == null) return { rv: null, dv: null, dz: null };
  const rv = r2(cur.rv);
  // Блока воспроизведения нет — Δ пусты («Изм от» без базиса); блок есть, а
  // направления/пары в нём нет — базис = 0 (пара появилась в новой версии).
  if (repro.size === 0) return { rv, dv: null, dz: null };
  const b = base ?? EMPTY;
  return { rv, dv: r2(cur.rv - b.rv), dz: r2(cur.pn - b.pn) };
}

/** Σ направлений (или одного) по набору групп — текущая сторона. */
function sumDirections(
  vitrine: Vitrine,
  groups: ReadonlySet<string>,
  directions: readonly string[] | null,
  months: MonthKey[],
  basisMonths: ReadonlySet<MonthKey>,
): Sums | null {
  const names = directions ?? [...vitrine.pairCalc.keys()].map((key) => key.slice(0, key.lastIndexOf("|")));
  let total: Sums | null = null;
  for (const direction of new Set(names)) {
    const t = directionTotals(vitrine, groups, direction, months, basisMonths);
    if (t.rv == null) continue;
    total = total == null ? { rv: t.rv, pn: t.pn } : add(total, { rv: t.rv, pn: t.pn });
  }
  return total;
}

/** Группы разреза, не входящие в золото (серебро — справочно). */
function silverGroups(vitrine: Vitrine): Set<string> {
  const gold = new Set(vitrine.gold);
  const silver = new Set<string>();
  for (const key of vitrine.pairCalc.keys()) {
    const group = key.slice(key.lastIndexOf("|") + 1);
    if (!gold.has(group)) silver.add(group);
  }
  return silver;
}

function sumRepro(pick: () => Iterable<Sums>): Sums {
  let total = EMPTY;
  for (const item of pick()) total = add(total, item);
  return total;
}

/** Блок «Выпуск» ИТОГА направления — только золото (П.2). */
export function directionRelease(
  vitrine: Vitrine,
  direction: string,
  months: MonthKey[],
  basisMonths: ReadonlySet<MonthKey>,
  repro: ReproIndex,
): ReleaseCell {
  const cur = sumDirections(vitrine, new Set(vitrine.gold), [direction], months, basisMonths);
  return toCell(cur, repro.directions.get(direction) ?? null, repro);
}

/** Блок «Выпуск» строки группы — пара «направление × группа» (П.1). */
export function pairRelease(
  vitrine: Vitrine,
  direction: string,
  group: string,
  months: MonthKey[],
  basisMonths: ReadonlySet<MonthKey>,
  repro: ReproIndex,
): ReleaseCell {
  const t = directionTotals(vitrine, new Set([group]), direction, months, basisMonths);
  return toCell(
    t.rv == null ? null : { rv: t.rv, pn: t.pn },
    repro.pairs.get(`${direction}|${group}`) ?? null,
    repro,
  );
}

/** «в т.ч. серебро» — справочно: Σ серебро-строк направления (всех — при null). */
export function silverRelease(
  vitrine: Vitrine,
  direction: string | null,
  months: MonthKey[],
  basisMonths: ReadonlySet<MonthKey>,
  repro: ReproIndex,
): ReleaseCell {
  const silver = silverGroups(vitrine);
  const cur = sumDirections(vitrine, silver, direction == null ? null : [direction], months, basisMonths);
  const base =
    repro.size === 0
      ? null
      : sumRepro(function* () {
          for (const [key, value] of repro.pairs) {
            const cut = key.lastIndexOf("|");
            if (silver.has(key.slice(cut + 1)) && (direction == null || key.slice(0, cut) === direction)) {
              yield value;
            }
          }
        });
  return toCell(cur, base, repro);
}

/** Блок «Выпуск» строки «ИТОГО (золото)»: Σ золотых пар всех направлений. */
export function totalRelease(
  vitrine: Vitrine,
  months: MonthKey[],
  basisMonths: ReadonlySet<MonthKey>,
  repro: ReproIndex,
): ReleaseCell {
  const cur = sumDirections(vitrine, new Set(vitrine.gold), null, months, basisMonths);
  const base = repro.size === 0 ? null : sumRepro(() => repro.directions.values());
  return toCell(cur, base, repro);
}

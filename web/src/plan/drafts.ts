// Стор черновиков экрана «План выпуска» (П.3 «Ввод», REQ-3): инлайн-клетки и
// формы пишут черновики, витрина пересчитывается живо; запись пачкой — П.4
// (REQ-5: POST /declared-inputs/load). ЧИСТЫЙ модуль: без DOM и API — node:test.
//
// Семантика Q8 (инлайн-перенос, решение владельца v6/v7): знаковый итог X→X+1
// (033/П.6: минус = обратный перенос) замещает исходящие ЧЕРНОВИКИ из X той же
// группы (приходящие +M не трогает).
// Сохранённый перенос того же полного ключа (группа · X · X+1) замещается в
// эффективном виде: запись П.4 по Р-8 перепишет ключ — превью обязано совпадать
// с пост-сохранённым состоянием. Откат сохранённого переноса — FR-031:
// отменяющая запись (в П.4 — строка с массой 0 той же пары периодов).

import { r2, type ManualInputs } from "./formulas.ts";

// ─── Разбор числа инлайн-ввода (порт parseNum прототипа) ────────────────────

/** «−12 000,5» → −12000.5; не-число и переполнение → null — правка не выходит.
 *  Типографский минус (U+2212) и тире (U+2013) читаются как минус: плейсхолдеры и
 *  тултипы печатают U+2212 («…или −40 000»), скопированный символ не должен
 *  давать «Введите число» (review 033, nit). */
export function parseNum(s: string): number | null {
  if (!s) return null;
  const t = s.replace(/[−–]/g, "-").replace(/\s/g, "").replace(",", ".");
  if (!/^-?\d+(\.\d+)?$/.test(t)) return null;
  const v = Number.parseFloat(t);
  if (!Number.isFinite(v) || Math.abs(v) > 1e9) return null;
  return r2(v);
}

/** Число в поле ввода: запятая десятичная, минус как есть. */
export function numToInput(v: number): string {
  return String(v).replace(".", ",");
}

// ─── Черновики ──────────────────────────────────────────────────────────────

/** Черновик корректировки объёма заказов (абсолют, г). */
export interface DraftCorrection {
  id: string;
  /** Направление витрины (имя PQ). */
  direction: string;
  group: string;
  month: string;
  value: number;
  /** Основание (Р-7) — опционально (030/П.4), external_ref может быть пустым. */
  basis?: string;
}

/** Черновик переноса X→X+1: знаковая масса (минус = обратный перенос X+1 → X,
 *  033/П.6); mass 0 в стор не кладётся — ввод 0 снимает черновик
 *  (`applyTransferClear`, 038/П.7), состав — в комментарии. */
export interface DraftTransfer {
  id: string;
  group: string;
  from: string;
  to: string;
  mass: number;
  /** Состав редактора «База ⟲ ± Плановый запуск» — в комментарий черновика. */
  comp?: string;
  /** Состав редактора (для предзаполнения при повторном открытии). */
  base?: number;
  delta?: number;
  basis?: string;
}

/** Откат сохранённого переноса (FR-031): отменяющая запись, ключ — пара. */
export interface DraftCancel {
  id: string;
  group: string;
  from: string;
  to: string;
  basis?: string;
}

export interface Drafts {
  corrections: DraftCorrection[];
  transfers: DraftTransfer[];
  cancels: DraftCancel[];
}

export const EMPTY_DRAFTS: Drafts = { corrections: [], transfers: [], cancels: [] };

let seq = 0;
function uid(prefix: string): string {
  seq = (seq + 1) % 1_000_000;
  return `${prefix}${Date.now().toString(36)}.${seq}`;
}

/** Ключ корректировки: направление × группа × месяц. */
export function corrKey(direction: string, group: string, month: string): string {
  return `${direction}|${group}|${month}`;
}

/** Ключ пары переноса: группа · X · X+1 (полный ключ declared по Р-8). */
export function trfKey(group: string, from: string, to: string): string {
  return `${group}|${from}|${to}`;
}

/** Поставить черновик корректировки: замещает черновик того же ключа. */
export function putCorrectionDraft(
  drafts: Drafts,
  d: Omit<DraftCorrection, "id">,
  savedValue?: number | null,
): Drafts {
  const key = corrKey(d.direction, d.group, d.month);
  // 036/П.3 (REQ-5): нулевой черновик гасится — значение клетки равно
  // сохранённому («правка → вернул как было») → черновика нет: не считается
  // в draftCount, «Сохранить» остаётся неактивной, пустая версия не пишется.
  if (savedValue != null && r2(d.value) === r2(savedValue)) {
    return removeCorrectionDraft(drafts, d.direction, d.group, d.month);
  }
  return {
    ...drafts,
    corrections: [
      ...drafts.corrections.filter(
        (x) => corrKey(x.direction, x.group, x.month) !== key,
      ),
      { ...d, id: uid("dc") },
    ],
  };
}

/** Пара черновиков перезаказа (030/П.3): ЕщеЗаяв(X) < 0 — выровнять дефицит.
 *  X получает +|Ez| (обнуляет ЕщеЗаяв), X+1 — −|Ez| (уменьшает ЕщеЗаяв на N);
 *  это ОБЫЧНЫЕ черновики корректировок П.2 (минус допустим), не новый тип входа.
 *  Значения складываются с ДЕЙСТВУЮЩИМИ корректировками (сохранённая + черновики
 *  того же ключа): черновик ключа замещает прежнюю — как ручной ввод, старая
 *  правка не теряется. Доступность X+1 (в окне и открыт) проверяет вызывающий
 *  (nextMonthInWindow, months.ts) — стор только кладёт пару. */
export function putReorderPair(
  drafts: Drafts,
  p: {
    direction: string;
    group: string;
    monthX: string;
    monthX1: string;
    /** Дефицит N = |ЕщеЗаяв(X)| > 0. */
    deficit: number;
    /** Действующая корректировка X (снимок + черновики, из витрины). */
    kmX: number | null;
    /** Действующая корректировка X+1 (null — нет; витрина X+1 вне окна). */
    kmX1: number | null;
  },
): Drafts {
  let d = putCorrectionDraft(drafts, {
    direction: p.direction,
    group: p.group,
    month: p.monthX,
    value: r2((p.kmX ?? 0) + p.deficit),
  });
  d = putCorrectionDraft(d, {
    direction: p.direction,
    group: p.group,
    month: p.monthX1,
    value: r2((p.kmX1 ?? 0) - p.deficit),
  });
  return d;
}

/** Откат черновика корректировки — удаление: клетка возвращается к базису. */
export function removeCorrectionDraft(
  drafts: Drafts,
  direction: string,
  group: string,
  month: string,
): Drafts {
  const key = corrKey(direction, group, month);
  return {
    ...drafts,
    corrections: drafts.corrections.filter(
      (x) => corrKey(x.direction, x.group, x.month) !== key,
    ),
  };
}

/** Сохранённая масса переноса полного ключа (группа · X · X+1) — «старое»
 *  значение клетки переноса: null — пары в сохранённых нет. 036/П.3 (REQ-5):
 *  черновик с массой = сохранённой — нулевой, гасится при вводе. */
export function savedTransferMass(
  saved: ManualInputs | undefined,
  group: string,
  from: string,
  to: string,
): number | null {
  const key = trfKey(group, from, to);
  return saved?.transfers.find((t) => trfKey(t.group, t.from, t.to) === key)
    ?.mass ?? null;
}

/**
 * Поставить черновик переноса (знаковая масса X→X+1, 033/П.6: минус = обратный
 * перенос). Q8: замещает ВСЕ исходящие черновики из X той же группы (любого
 * X+1 — приходящие +M не трогает).
 */
export function putTransferDraft(
  drafts: Drafts,
  d: Omit<DraftTransfer, "id">,
  savedMass?: number | null,
): Drafts {
  // 036/П.3 (REQ-5): итог = сохранённому переносу той же пары — нулевой
  // черновик, гасится (клетка возвращается к сохранённой записи).
  if (savedMass != null && r2(d.mass) === r2(savedMass)) {
    return {
      ...drafts,
      transfers: drafts.transfers.filter(
        (x) => trfKey(x.group, x.from, x.to) !== trfKey(d.group, d.from, d.to),
      ),
    };
  }
  const rest = drafts.transfers.filter((x) => !(x.group === d.group && x.from === d.from));
  return { ...drafts, transfers: [...rest, { ...d, id: uid("dt") }] };
}

/** Убрать черновик переноса по id ([Убрать] в форме «список и откаты»). */
export function removeTransferDraft(drafts: Drafts, id: string): Drafts {
  return { ...drafts, transfers: drafts.transfers.filter((x) => x.id !== id) };
}

/** Убрать исходящий черновик переноса из месяца X ([Откатить] тултипа клетки). */
export function removeOutgoingTransferDraft(
  drafts: Drafts,
  group: string,
  from: string,
): Drafts {
  return {
    ...drafts,
    transfers: drafts.transfers.filter((x) => !(x.group === group && x.from === from)),
  };
}

/** Исход 038/П.7 «ввод 0 = убрать перенос» (таблица Р.3, вариант Б). */
export type TransferClearOutcome =
  /** Черновик без сохранённой записи той же пары — снят: переноса нет. */
  | "cleared_draft"
  /** Черновик поверх сохранённого переноса — снят: действует сохранённая запись. */
  | "restored_saved"
  /** Только сохранённый перенос: убрать нельзя (сервер не принимает 0), ничего не меняется. */
  | "saved_only"
  /** Переноса нет — ничего не меняется. */
  | "nothing";

/**
 * Ввод 0 в клетку/редактор переноса (038/П.7, решение владельца — вариант Б:
 * сервер не трогаем). Исходящий черновик из X ищется как в
 * `putTransferDraft` / `removeOutgoingTransferDraft` (Q8: из X той же группы
 * не больше одного); «поверх сохранённого» = в снимке есть перенос той же
 * пары (группа · X · X+1), `savedTransferMass !== null`:
 *  - черновик есть, сохранённого нет → снять черновик (`cleared_draft`);
 *  - черновик поверх сохранённого → снять черновик, сохранённый снова
 *    действует (`restored_saved`);
 *  - только сохранённый → ничего не меняется (`saved_only`): строка mass 0
 *    ушла бы в пачку и получила 422 — откат FR-031 (`cancelSavedTransfer`)
 *    здесь НЕ создаётся и не трогается;
 *  - переноса нет → ничего не меняется (`nothing`).
 * Черновик с mass 0 в стор не попадает — строкой переноса 0 не уходит.
 */
export function applyTransferClear(
  drafts: Drafts,
  saved: ManualInputs | undefined,
  group: string,
  from: string,
  to: string,
): { drafts: Drafts; outcome: TransferClearOutcome } {
  const hasDraft = drafts.transfers.some((x) => x.group === group && x.from === from);
  const savedMass = savedTransferMass(saved, group, from, to);
  if (!hasDraft) {
    return { drafts, outcome: savedMass != null ? "saved_only" : "nothing" };
  }
  return {
    drafts: removeOutgoingTransferDraft(drafts, group, from),
    outcome: savedMass != null ? "restored_saved" : "cleared_draft",
  };
}

/** FR-031: откат сохранённого переноса — отменяющая запись (идемпотентно). */
export function cancelSavedTransfer(
  drafts: Drafts,
  group: string,
  from: string,
  to: string,
  basis?: string,
): Drafts {
  const key = trfKey(group, from, to);
  if (drafts.cancels.some((c) => trfKey(c.group, c.from, c.to) === key)) return drafts;
  return { ...drafts, cancels: [...drafts.cancels, { group, from, to, basis, id: uid("dx") }] };
}

/** Сохранённый перенос уже помечен откатом (черновик отменяющей записи). */
export function transferIsCancelled(
  drafts: Drafts,
  group: string,
  from: string,
  to: string,
): boolean {
  const key = trfKey(group, from, to);
  return drafts.cancels.some((c) => trfKey(c.group, c.from, c.to) === key);
}

/** Отменить черновик-откат до «Сохранить»: сохранённый перенос возвращается. */
export function removeCancelDraft(
  drafts: Drafts,
  group: string,
  from: string,
  to: string,
): Drafts {
  const key = trfKey(group, from, to);
  return {
    ...drafts,
    cancels: drafts.cancels.filter((c) => trfKey(c.group, c.from, c.to) !== key),
  };
}

/** Число черновиков (кнопка «Сохранить (N)», N = правки + откат-записи). */
export function draftCount(drafts: Drafts): number {
  return drafts.corrections.length + drafts.transfers.length + drafts.cancels.length;
}

// ─── Эффективные declared-входы: снимок + черновики поверх ──────────────────

/**
 * Действующие входы витрины: сохранённые (снимок) с черновиками поверх.
 * Корректировка: черновик ключа перекрывает сохранённую (последняя — действующая).
 * Перенос: черновик полного ключа (группа·X·X+1) перекрывает сохранённый, откат
 * (FR-031) убирает сохранённый. Черновики помечены isDraft — тултипы стр. 2
 * собирают их основания (cmpTipData).
 */
export function effectiveManual(saved: ManualInputs, drafts: Drafts): ManualInputs {
  const corrections = saved.corrections
    .filter(
      (c) =>
        !drafts.corrections.some((dc) =>
          corrKey(dc.direction, dc.group, dc.month) === corrKey(c.direction, c.group, c.month),
        ),
    )
    .concat(drafts.corrections.map((d) => ({ ...d, isDraft: true })));
  const overridden = new Set(drafts.transfers.map((t) => trfKey(t.group, t.from, t.to)));
  const cancelled = new Set(drafts.cancels.map((c) => trfKey(c.group, c.from, c.to)));
  const transfers = saved.transfers
    .filter(
      (t) =>
        !overridden.has(trfKey(t.group, t.from, t.to)) &&
        !cancelled.has(trfKey(t.group, t.from, t.to)),
    )
    .concat(drafts.transfers.map((d) => ({ ...d, isDraft: true })));
  return { corrections, transfers };
}

// ─── Основания действующих входов из аудита (GET /declared-inputs/audit) ─────

/** Поля аудита, нужные экрану: основание (external_ref) полного ключа. */
export interface AuditBasisItem {
  period: string;
  request_period: string;
  direction_code: string;
  analytic_group_code: string;
  external_ref: string;
}

/**
 * Основания к действующим входам из аудита: снимок GET текущих масс оснований
 * НЕ несёт (контракт П.2), их несёт только аудит; «свежими первыми» — первая
 * запись полного ключа задаёт основание действующей строки. Корректировки
 * сопоставляются по коду направления (имя витрины → код — словарь вызывающего),
 * переносы — по паре периодов (направление у переноса групповое, не участвует).
 */
export function attachAuditBasis(
  saved: ManualInputs,
  audit: AuditBasisItem[],
  codeToName: Record<string, string>,
): ManualInputs {
  const corrBasis = new Map<string, string>();
  const trfBasis = new Map<string, string>();
  for (const a of audit) {
    if (a.period === a.request_period) {
      const k = `${a.direction_code}|${a.analytic_group_code}|${a.period}`;
      if (!corrBasis.has(k)) corrBasis.set(k, a.external_ref);
    } else {
      const k = `${a.analytic_group_code}|${a.request_period}|${a.period}`;
      if (!trfBasis.has(k)) trfBasis.set(k, a.external_ref);
    }
  }
  const nameToCode = new Map(
    Object.entries(codeToName).map(([code, name]) => [name, code]),
  );
  return {
    corrections: saved.corrections.map((c) => ({
      ...c,
      basis:
        corrBasis.get(
          `${nameToCode.get(c.direction) ?? c.direction}|${c.group}|${c.month}`,
        ) ?? c.basis,
    })),
    transfers: saved.transfers.map((t) => ({
      ...t,
      basis: trfBasis.get(`${t.group}|${t.from}|${t.to}`) ?? t.basis,
    })),
  };
}

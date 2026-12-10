// Формулы витрины «План выпуска» — ЧИСТЫЙ модуль (REQ-4, порт derive/summary прототипа
// 023 Э2-Д по канонической записи спеки §5). Без DOM и API: вход — нормализованный снимок
// операндов, выход — расчётная витрина. Дисциплина чисел прототипа: каждое вычисленное
// значение квантуется к 2 знакам (r2) — эталон смоука 023.

export type MonthKey = string; // «2026-12» — первый день месяца, ISO-дата

/**
 * Квантование к 2 знакам (граммы витрины) — половинки half-up по образцу
 * СЕРВЕРА (эталон, REQ-8/канон 027): `src/app/planning/formulas.py` — exact-Decimal
 * `floor(x*100 + 0.5)`. Фронт повторяет математику без float-шума: целочисленный
 * масштаб 1e-3 (операнды — массы `Numeric(18,3)`, формулы аддитивны — масштаб
 * не дробится); `Math.round(x*100)` на x.xx5 уходил вниз, когда float64-произведение
 * ложилось ниже половины (030/П.7, backlog 230: записанная версия ≠ предпросмотр).
 */
export function r2(x: number): number {
  const s = Math.round(x * 1000); // точный целочисленный масштаб (≤ 3 знака + float-шум сумм)
  return Math.floor((s + 5) / 10) / 100;
}

const RU = new Intl.NumberFormat("ru-RU", {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

/** Масса к показу: «—» для NULL/undefined (NULL ≠ 0), иначе ru-RU 2 знака. */
export function fmt(v: number | null | undefined): string {
  return v == null ? "—" : RU.format(v);
}

const RU0 = new Intl.NumberFormat("ru-RU", {
  minimumFractionDigits: 0,
  maximumFractionDigits: 0,
});

/**
 * Корректировка к показу (В5/П.9): без дробной части, 0 знаков — ТОЛЬКО
 * отображение (клетки, тултипы, формы, предпросмотр, экспорт); ввод и запись
 * в БД остаются с 2 знаками (граммы, Р-5). «—» для NULL (NULL ≠ 0).
 */
export function fmtC(v: number | null | undefined): string {
  return v == null ? "—" : RU0.format(v);
}

// ─── Вход витрины (нормализованный снимок операндов GET /planning/release-plan) ─────────

export interface OrdersMonthInput {
  /** План прошлый (базис). NULL — версии/строки нет: показ «—», в формулу 0. */
  planPrev: number | null;
  /** Факт утверждённых заказов (ЗаяУтв). NULL — строк слепка нет. */
  zayaUtv: number | null;
  /** ЗаяУтвД — производная (вид договора «Д»), справочно, в формулы не входит. */
  zayaUtvD: number | null;
  /** Остатки к запуску за месяц слепка (вход снимка; витрина сворачивает в Σ
   *  за весь слепок — В9, отнесение — В2). NULL — остатков нет. */
  ost: number | null;
}

export interface OrdersRowInput {
  /** Имя направления витрины (PQ-переработка channel). */
  direction: string;
  /** Код аналитической группы. */
  group: string;
  /** ЗаяНеСогл — срез на дату, одна на строку (не по месяцам). */
  nesogl: number | null;
  months: Partial<Record<MonthKey, OrdersMonthInput>>;
}

export interface GroupMonthInput {
  /** Запущено (ФактПлан). */
  zap: number | null;
  /** Брак запуска (ФактБрак). */
  brak: number | null;
  /** Годовой ФП (стр. 2 «Год ФП»). NULL — годового плана на месяц нет. */
  god: number | null;
  /** 028/П.8 (REQ-8, дефект живой приёмки 07.12): «Итого»-строка базиса плана
   *  ВЫПУСКА на месяц — отдельный индекс, НЕ Σ план-прошлых строк группы
   *  (смешение разрезов: направленческие строки — план заказов, «Итого» —
   *  выпуск; вычитание Σ направлений занижало «Изм от»). NULL — «Итого»-строки
   *  нет: «—». Базиса нет вовсе — поле пусто целиком (izdTitle без даты). */
  bp?: number | null;
}

export interface GroupInput {
  group: string;
  months: Partial<Record<MonthKey, GroupMonthInput>>;
}

export interface ScreenInput {
  /** Месяцы окна ПО ПОРЯДКУ (window GET); индексы сквозные для замков и расчётов. */
  months: MonthKey[];
  rows: OrdersRowInput[];
  groups: GroupInput[];
  /** Золото-группы (после скрытия — 00001–00005; В4/П.4): балансы «Заказы»/
   *  «Выпуск» и Δ — только они, «как в Сравнении Итогов»; серебро-строки видимы,
   *  в ИТОГО/балансы не входят. Нет поля — все группы (фикстуры). */
  gold?: string[];
}

// ─── Ручные входы (declared; сохранённые и черновики одним списком — черновик ПОСЛЕ
// сохранённого того же ключа перекрывает его, как corrValue прототипа) ──────────────────

export interface ManualCorrection {
  direction: string;
  group: string;
  month: MonthKey;
  /** АБСОЛЮТ согласованного, граммы (может быть отрицательным — честно). */
  value: number;
  /** Основание (external_ref, Р-7) — опционально (030/П.4). */
  basis?: string;
  isDraft?: boolean;
}

export interface ManualTransfer {
  group: string;
  from: MonthKey;
  to: MonthKey;
  /** Итог-абсолют переноса X → X+1 (в X −M, в X+1 +M, конвенция §5). */
  mass: number;
  basis?: string;
  /** Состав ввода «База … ± запуск …» — в комментарии черновика. */
  comp?: string;
  isDraft?: boolean;
}

export interface ManualInputs {
  corrections: ManualCorrection[];
  transfers: ManualTransfer[];
}

// ─── Расчёт витрины ─────────────────────────────────────────────────────────────────────

export interface RowMonthCalc {
  /** План прошлый — сырое значение для показа («—» = NULL). */
  pp: number | null;
  /** ЗаяУтв — сырое значение для показа. */
  zu: number | null;
  /** ЗаяУтвД (справочно). */
  zayaUtvD: number | null;
  /** Действующая корректировка (NULL — не задано; 0 — законное значение). */
  km: number | null;
  /** ЕщеЗаяв: закрытый 0; первый открытый M1 — формула M0+M1; прочие — pp−zu+km. */
  ez: number;
  /** План новый = ЗаяУтв + ЕщеЗаяв (баланс «Заказы»). */
  pn: number;
}

export interface GroupMonthCalc {
  /** Сумма остатков строк группы за МЕСЯЦ («—» = ни у одной строки нет; ⟲ редактор переноса). */
  ost: number | null;
  /** Остатки группы — единая сумма за весь слепок (колонка «Остатки», В9). */
  ostTotal: number | null;
  /** Остатки, входящие в плановый выпуск ЭТОГО месяца: вся сумма — только месяцу отнесения (В2). */
  ostIn: number;
  zap: number | null;
  brak: number | null;
  /** Запущено − брак. */
  zmb: number;
  /** ЕщеЗаяв группы = Σ ЕщеЗаяв строк группы. */
  ez: number;
  /** План новый группы = Σ ПланНовый строк группы. */
  pn: number;
  /** C(X) = ПереносВ − ПереносИз (знаковая клетка переноса). */
  tr: number;
  /** Плановый выпуск = (Запущено − Брак) + Остатки(месяца отнесения) + ЕщеЗаяв + C(X). */
  pv: number;
  /** Годовой ФП. */
  god: number | null;
  /** «План прошлый» группы за месяц = Σ ПП строк (при базисе — план базисной
   *  версии; основа «Изм от <as_of>» стр. 2, В11/окно 026). NULL — ни у одной
   *  строки группы нет плана на месяц. */
  bp: number | null;
}

export interface BalanceMonth {
  month: MonthKey;
  /** Баланс «Заказы» = Σ ПланНовый (золото-группы, В4/П.4). */
  b1: number;
  /** Баланс «Выпуск» = Σ ПлановыйВыпуск (золото-группы, В4/П.4). */
  b2: number;
  /** ΔЗаказы = b1 − b1(X−1); первый месяц окна — NULL («—», Q5). */
  d1: number | null;
  d2: number | null;
  div: number | null;
}

export interface Vitrine {
  /** key `direction|group` → расчёт по месяцам окна (индекс = индексу months). */
  rowCalc: Map<string, RowMonthCalc[]>;
  /** key группы (код) → расчёт по месяцам окна. */
  groups: Map<string, GroupMonthCalc[]>;
  bal: BalanceMonth[];
  /** Индекс первого открытого месяца (M1) или −1. */
  fo: number;
  /** Месяц отнесения остатков (В2): вся сумма входит в pv только этого месяца. */
  ostAssign: MonthKey | null;
}

/** Действующая корректировка ключа: последняя в списке (черновики кладутся после). */
export function correctionValue(
  manual: ManualInputs,
  direction: string,
  group: string,
  month: MonthKey,
): ManualCorrection | null {
  let found: ManualCorrection | null = null;
  for (const c of manual.corrections) {
    if (c.direction === direction && c.group === group && c.month === month) found = c;
  }
  return found;
}

/** Знаковая клетка переноса C(X) = ПереносВ(X) − ПереносИз(X). */
export function transferCell(group: string, month: MonthKey, transfers: ManualTransfer[]): number {
  let c = 0;
  for (const t of transfers) {
    if (t.group !== group) continue;
    if (t.to === month) c += t.mass;
    if (t.from === month) c -= t.mass;
  }
  return r2(c);
}

/** Индекс первого открытого месяца окна (M1). */
export function firstOpenIdx(locks: boolean[]): number {
  for (let i = 0; i < locks.length; i++) if (locks[i]) return i;
  return -1;
}

/**
 * ЕщеЗаяв(X) — спека §5:
 *  - закрытый X → 0 (месяц материализован);
 *  - первый открытый M1 (и не первый месяц окна) → [ПП(M0)+ПП(M1)] − [ЗУ(M0)+ЗУ(M1)] + КМ(M1):
 *    недобор последнего закрытого M0 вливается в заявку M1 (глубина — один месяц, 23.11);
 *  - прочие открытые → ПП − ЗУ + КМ.
 * NULL-операнд в аддитивной формуле даёт 0. Отрицательное — честно, без клиппинга.
 */
function ezAt(
  row: OrdersRowInput,
  months: MonthKey[],
  mi: number,
  locks: boolean[],
  fo: number,
  km: number,
): number {
  if (!locks[mi]) return 0;
  const cur = row.months[months[mi]];
  const pp = cur?.planPrev ?? 0;
  const zu = cur?.zayaUtv ?? 0;
  if (fo === mi && mi > 0) {
    // M0 — месяц перед первым открытым (замки ручные: M0 всегда закрыт по построению fo).
    const prev = row.months[months[mi - 1]];
    const pp0 = prev?.planPrev ?? 0;
    const zu0 = prev?.zayaUtv ?? 0;
    return r2(pp0 + pp - zu0 - zu + km);
  }
  return r2(pp - zu + km);
}

/** Полная сборка витрины: снимок + действующие входы + ручные замки + месяц
 *  отнесения остатков (В2: вся сумма остатков входит в pv только назначенного
 *  месяца; null/вне окна — остатки в расчёт не входят). */
export function computeAll(
  input: ScreenInput,
  manual: ManualInputs,
  locks: boolean[],
  ostAssign: MonthKey | null = null,
): Vitrine {
  const months = input.months;
  const fo = firstOpenIdx(locks);

  const rowCalc = new Map<string, RowMonthCalc[]>();
  for (const row of input.rows) {
    const per: RowMonthCalc[] = [];
    for (let mi = 0; mi < months.length; mi++) {
      const cur = row.months[months[mi]];
      const kmRow = correctionValue(manual, row.direction, row.group, months[mi]);
      const km = kmRow?.value ?? null;
      const zu = cur?.zayaUtv ?? null;
      const ez = ezAt(row, months, mi, locks, fo, km ?? 0);
      per.push({
        pp: cur?.planPrev ?? null,
        zu,
        zayaUtvD: cur?.zayaUtvD ?? null,
        km,
        ez,
        pn: r2((zu ?? 0) + ez),
      });
    }
    rowCalc.set(`${row.direction}|${row.group}`, per);
  }

  const groups = new Map<string, GroupMonthCalc[]>();
  for (const g of input.groups) {
    const rowsOfGroup = input.rows.filter((r) => r.group === g.group);
    // В2/В9: остатки группы — единая сумма за весь слепок (NULL — ни у одной
    // строки нет остатка ни в одном месяце).
    let ostTotal = 0;
    let ostAny = false;
    for (const row of rowsOfGroup) {
      for (const m of months) {
        const v = row.months[m]?.ost;
        if (v != null) {
          ostTotal += v;
          ostAny = true;
        }
      }
    }
    const ostSum = ostAny ? r2(ostTotal) : null;
    const per: GroupMonthCalc[] = [];
    for (let mi = 0; mi < months.length; mi++) {
      const key = months[mi];
      let ost = 0;
      let ostHas = false;
      let ez = 0;
      let pn = 0;
      for (const row of rowsOfGroup) {
        const cur = row.months[key];
        if (cur?.ost != null) {
          ost += cur.ost;
          ostHas = true;
        }
        const rc = rowCalc.get(`${row.direction}|${row.group}`)?.[mi];
        if (rc) {
          ez += rc.ez;
          pn += rc.pn;
        }
      }
      const gm = g.months[key];
      const zap = gm?.zap ?? null;
      const brak = gm?.brak ?? null;
      // 028/П.8: план базисной версии ВЫПУСКА = «Итого»-строки базиса (индекс
      // модели), не Σ план-прошлых строк группы — смешение разрезов (07.12).
      const bp = gm?.bp ?? null;
      const zmb = r2((zap ?? 0) - (brak ?? 0));
      const tr = transferCell(g.group, key, manual.transfers);
      const ostIn = key === ostAssign ? (ostSum ?? 0) : 0;
      const pv = r2(zmb + ostIn + ez + tr);
      per.push({
        ost: ostHas ? r2(ost) : null,
        ostTotal: ostSum,
        ostIn,
        zap,
        brak,
        zmb,
        ez: r2(ez),
        pn: r2(pn),
        tr,
        pv,
        god: gm?.god ?? null,
        bp,
      });
    }
    groups.set(g.group, per);
  }

  const bal: BalanceMonth[] = months.map((month, mi) => {
    let b1 = 0;
    let b2 = 0;
    // В4/П.4: балансы и Δ — золото-группы («как в Сравнении Итогов»); серебро
    // остаётся видимым в таблицах, но в балансы не входит.
    const balGroups = new Set(input.gold ?? input.groups.map((g) => g.group));
    for (const g of input.groups) {
      if (!balGroups.has(g.group)) continue;
      const gc = groups.get(g.group)?.[mi];
      if (gc) {
        b1 += gc.pn;
        b2 += gc.pv;
      }
    }
    return { month, b1: r2(b1), b2: r2(b2), d1: null, d2: null, div: null };
  });
  for (let i = 1; i < bal.length; i++) {
    const d1 = r2(bal[i].b1 - bal[i - 1].b1);
    const d2 = r2(bal[i].b2 - bal[i - 1].b2);
    bal[i].d1 = d1;
    bal[i].d2 = d2;
    bal[i].div = r2(d1 - d2);
  }

  return { rowCalc, groups, bal, fo, ostAssign };
}

// ─── Панель балансов: градуировка Q3 (визуальная, блокировки нет) ───────────────────────

export type BalanceSignalCls = "neu" | "amb" | "red";

/** Сигнал расхождения: |div| / масштаб ≥ 2 % — красный, ≥ 0,5 % — янтарный, иначе нейтральный. */
export function balSignal(b: BalanceMonth): { cls: BalanceSignalCls; label: string } {
  if (b.div == null) return { cls: "neu", label: "—" };
  const scale = Math.max(Math.abs(b.b1), Math.abs(b.b2), 1);
  const pct = Math.abs(b.div) / scale;
  if (pct >= 0.02) return { cls: "red", label: `расх. ${(pct * 100).toFixed(1)}%` };
  if (pct >= 0.005) return { cls: "amb", label: `расх. ${(pct * 100).toFixed(1)}%` };
  return { cls: "neu", label: "в допуске" };
}

// ─── Редактор переноса «База ⟲ ± Плановый запуск = итог» (итерация 6) ───────────────────

/** Черновик переноса из редактора: итог-абсолют + состав в комментарии. Итог ≤ 0 — не пишется. */
export function buildTransferDraft(base: number, delta: number): {
  mass: number;
  comp: string;
} | null {
  const mass = r2(base + delta);
  if (mass <= 0) return null;
  const comp = `База ${fmt(base)} + запуск ${delta >= 0 ? "+" : "−"}${fmt(Math.abs(delta))}`;
  return { mass, comp };
}

// ─── Стр. 2: тултипы «Изм от "дата"» и кг-формат ────────────────────────────────────────

/** Компактный кг-формат (г/1000): целое без дроби, иначе 1–2 знака; знак ±; минус типографский. */
export function kgC(v: number): string {
  const kg = v / 1000;
  const rr = Math.round(kg * 100) / 100;
  const a = Math.abs(rr);
  let s: string;
  if (Math.abs(a - Math.round(a)) < 1e-9) s = String(Math.round(a));
  else if (Math.abs(a * 10 - Math.round(a * 10)) < 1e-9) s = (Math.round(a * 10) / 10).toFixed(1);
  else s = a.toFixed(2);
  return (v < 0 ? "−" : "+") + s.replace(".", ",") + "кг";
}

export interface TipClaim {
  dir: string;
  sum: number;
  basis: string;
}

export interface TipTransfer {
  /** Знак клетки месяца: исходящий −1, приходящий +1. */
  sign: 1 | -1;
  mass: number;
  basis: string;
}

/**
 * Строки тултипа «Изм от "дата"» (состав итерации 5 п.(а)–(б), возвращён итерацией 7):
 * (а) изменения по направлениям (заявки) с комментарием — агрегация по «направление+комментарий»;
 * (б) переносы выпуска при непустом комментарии, знак — клетки месяца.
 * gn = null → ИТОГО (только золото-группы — состав передаёт вызывающий).
 */
export function cmpTipData(
  manual: ManualInputs,
  group: string | null,
  groupUniverse: string[],
  month: MonthKey,
): { claims: TipClaim[]; transfers: TipTransfer[] } {
  const groups = group == null ? groupUniverse : [group];
  const claims = new Map<string, TipClaim>();
  for (const c of manual.corrections) {
    if (!groups.includes(c.group) || c.month !== month) continue;
    if (!c.basis || !c.basis.trim()) continue;
    const key = `${c.direction}|${c.basis}`;
    const existing = claims.get(key);
    if (existing) existing.sum = r2(existing.sum + c.value);
    else claims.set(key, { dir: c.direction, sum: r2(c.value), basis: c.basis });
  }
  const transfers: TipTransfer[] = [];
  for (const t of manual.transfers) {
    if (!groups.includes(t.group)) continue;
    if (t.from !== month && t.to !== month) continue;
    if (!t.basis || !t.basis.trim()) continue;
    transfers.push({ sign: t.to === month ? 1 : -1, mass: t.mass, basis: t.basis });
  }
  return { claims: [...claims.values()], transfers };
}

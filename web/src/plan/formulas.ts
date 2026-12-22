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

/** Клетка переноса к показу со ЗНАКОМ клетки: «−51 681,06» / «+5 000,00»
 *  (033/П.6). Знак клетки ≠ знак массы: from-месяц получает −M, to-месяц +M —
 *  отрицательная масса переворачивает клетки (минус = обратный перенос X+1 → X). */
export function signedG(v: number): string {
  return (v < 0 ? "−" : "+") + fmt(Math.abs(v));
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

export interface DirGroupMonthInput {
  /** Запущено (ФактПлан) пары. */
  zap: number | null;
  /** Брак запуска (ФактБрак) пары — ФАКТ, не рабочее значение (REQ-4 считает его). */
  brak: number | null;
}

/** 033/REQ-1: пары (направление × группа) с запуском/браком — «Расчётный
 *  выпуск» по направлениям считается от пар, не от групп. */
export interface DirGroupInput {
  direction: string;
  group: string;
  months: Partial<Record<MonthKey, DirGroupMonthInput>>;
}

export interface ScreenInput {
  /** Месяцы окна ПО ПОРЯДКУ (window GET); индексы сквозные для замков и расчётов. */
  months: MonthKey[];
  rows: OrdersRowInput[];
  groups: GroupInput[];
  /** 033/REQ-1: пары направления × группа с запуском/браком фактов. */
  dirGroups?: DirGroupInput[];
  /** 033/REQ-3: справочник «% планового брака» (код группы → доля); отсутствие записи — 0%. */
  scrapRates?: Record<string, number>;
  /** 033/REQ-4: месяц среза слепка (первый день месяца as_of, «2026-12-01»);
   *  null — слепка нет: рабочее значение брака = факт. */
  asOfMonth?: MonthKey | null;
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
  /** Знаковая масса переноса X → X+1: в X −M, в X+1 +M; минус = обратный
   *  перенос X+1 → X (033/П.6, конвенция §5). */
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
  /** 033/REQ-4: брак — РАБОЧЕЕ значение (закрытый месяц = факт; месяц as_of =
   *  max(факт, фактЗапуск × %АГ); будущий = 0). В формуле ПВ — только оно. */
  brak: number;
  /** Факт брака (сырьё тултипа «факт X · прогноз Y»); null — факта нет. */
  brakFact: number | null;
  /** Прогнозная часть (фактЗапуск × %АГ) — только в месяце as_of; null — прочие. */
  brakForecast: number | null;
  /** Запущено − брак (рабочее значение брака, REQ-4). */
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

/** 033/REQ-1: расчёт месяца НАПРАВЛЕНИЯ — операнды «Расчётного выпуска»
 *  (ΣЗапуск − ΣБрак рабочего) + Остатки + ΣЕщеЗаяв; суммы пар (направление ×
 *  группа) и строк заказов направления. */
export interface DirMonthCalc {
  /** Σ факта запуска пар направления; null — запуска нет ни у одной пары. */
  zap: number | null;
  /** Σ рабочих значений брака пар (REQ-4). */
  brak: number;
  /** Σ факта брака пар; null — факта нет. */
  brakFact: number | null;
  /** Σ прогнозов пар — только в месяце as_of (REQ-4); null — прочие месяцы. */
  brakForecast: number | null;
  /** Σ остатков строк направления за месяц; null — ни у одной строки нет. */
  ost: number | null;
  /** ЕщеЗаяв направления = Σ ЕщеЗаяв строк. */
  ez: number;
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
  /** 033/REQ-1: расчёт по направлениям («Расчётный выпуск»: zap/брак/ost/ez). */
  dirCalc: Map<string, DirMonthCalc[]>;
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

/**
 * Брак(X) — РАБОЧЕЕ значение (033/REQ-4, решение владельца 14.12; порт
 * `working_brak` сервера — паритет держат общие фикстуры):
 *   X закрыт (month < asOf) → факт (null = 0);
 *   X = месяц as_of → max(факт, фактЗапуск × %АГ);
 *   X будущий → 0.
 * Возвращает {brak, forecast}: рабочее входит во все формулы (ПВ, балансы,
 * свёртка записи); прогноз — только в месяце as_of (тултип «факт X · прогноз Y»).
 * Закрытость — от месяца as_of СЛЕПКА, не от замков экрана. asOfMonth = null
 * (слепка нет — фикстуры): всё «закрыто» → факт, консервативно.
 *
 * Прогноз = фактЗапуск × %АГ считается ЦЕЛОЧИСЛЕННО, без r2 (review 033 к.2,
 * must_fix): r2 — двойное округление через масштаб 1e-3, спроектированное для
 * АДДИТИВНЫХ формул с массами ≤ 3 знаков; произведение «запуск (3 зн.) × доля
 * (4 зн., Numeric(6,4))» имеет до 7 знаков, и в окне x.xx45…x.xx4999 r2 округлял
 * вверх, а сервер (formulas.py r2 = одиночное floor(x·100 + 0.5)) — вниз:
 * 1.249 × 0.1 → фронт 0.13 против 0.12 сервера (экран ≠ запись на 0.01 г).
 * Здесь Zi = round(zap·1e3), Ri = round(rate·1e4), P = Zi·Ri (масштаб 1e-7),
 * floor((P + 50000) / 1e5) / 100 = точное floor(x·100 + 0.5)/100 (P < 2^53 для
 * масс до ~900 т; эталон — tests/test_planning_formulas_033.py и фикстура 033).
 * dir_calc идёт через ту же функцию — паритет держится в обоих разрезах.
 */
export function workingBrak(
  month: MonthKey,
  zap: number | null,
  brak: number | null,
  rate: number,
  asOfMonth: MonthKey | null,
): { brak: number; forecast: number | null } {
  if (asOfMonth == null || month < asOfMonth) return { brak: r2(brak ?? 0), forecast: null };
  if (month === asOfMonth) {
    const zapInt = Math.round((zap ?? 0) * 1000);
    const rateInt = Math.round(rate * 10000);
    const product = zapInt * rateInt; // zap × rate в масштабе 1e-7
    const forecast = Math.floor((product + 50000) / 100000) / 100;
    return { brak: Math.max(r2(brak ?? 0), forecast), forecast };
  }
  return { brak: 0, forecast: null };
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
  const asOfMonth = input.asOfMonth ?? null;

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
      // 033/REQ-4: брак — рабочее значение (закрытый = факт; as_of =
      // max(факт, фактЗапуск × %АГ); будущий = 0); ПВ — по рабочему.
      const rate = input.scrapRates?.[g.group] ?? 0;
      const brakW = workingBrak(key, zap, brak, rate, asOfMonth);
      // 028/П.8: план базисной версии ВЫПУСКА = «Итого»-строки базиса (индекс
      // модели), не Σ план-прошлых строк группы — смешение разрезов (07.12).
      const bp = gm?.bp ?? null;
      const zmb = r2((zap ?? 0) - brakW.brak);
      const tr = transferCell(g.group, key, manual.transfers);
      const ostIn = key === ostAssign ? (ostSum ?? 0) : 0;
      const pv = r2(zmb + ostIn + ez + tr);
      per.push({
        ost: ostHas ? r2(ost) : null,
        ostTotal: ostSum,
        ostIn,
        zap,
        brak: brakW.brak,
        brakFact: brak,
        brakForecast: brakW.forecast,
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

  // 033/REQ-1: направленческий расчёт — операнды «Расчётного выпуска»:
  // (ΣЗапуск − ΣБрак рабочего) + Остатки + ΣЕщеЗаяв. Состав направлений —
  // пары dirGroups ∪ строки заказов (ost/ez живут в строках); порядок сортирован —
  // детерминизм (как сервер compute_rollup).
  const dirCodes = new Set<string>();
  for (const dg of input.dirGroups ?? []) dirCodes.add(dg.direction);
  for (const row of input.rows) dirCodes.add(row.direction);
  const dirCalc = new Map<string, DirMonthCalc[]>();
  for (const direction of [...dirCodes].sort()) {
    const pairsOfDir = (input.dirGroups ?? []).filter((dg) => dg.direction === direction);
    const rowsOfDir = input.rows.filter((r) => r.direction === direction);
    const perDir: DirMonthCalc[] = [];
    for (let mi = 0; mi < months.length; mi++) {
      const key = months[mi];
      let zap = 0;
      let zapAny = false;
      let brak = 0;
      let fact = 0;
      let factAny = false;
      let forecast = 0;
      let forecastAny = false;
      for (const dg of pairsOfDir) {
        const gm = dg.months[key];
        if (gm == null) continue;
        if (gm.zap != null) {
          zap += gm.zap;
          zapAny = true;
        }
        if (gm.brak != null) {
          fact += gm.brak;
          factAny = true;
        }
        const rate = input.scrapRates?.[dg.group] ?? 0;
        const w = workingBrak(key, gm.zap, gm.brak, rate, asOfMonth);
        brak += w.brak;
        if (w.forecast != null) {
          forecast += w.forecast;
          forecastAny = true;
        }
      }
      let ez = 0;
      let ost = 0;
      let ostAny = false;
      for (const row of rowsOfDir) {
        const rc = rowCalc.get(`${row.direction}|${row.group}`)?.[mi];
        if (rc) ez += rc.ez;
        const om = row.months[key]?.ost;
        if (om != null) {
          ost += om;
          ostAny = true;
        }
      }
      perDir.push({
        zap: zapAny ? r2(zap) : null,
        brak: r2(brak),
        brakFact: factAny ? r2(fact) : null,
        brakForecast: forecastAny ? r2(forecast) : null,
        ost: ostAny ? r2(ost) : null,
        ez: r2(ez),
      });
    }
    dirCalc.set(direction, perDir);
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

  return { rowCalc, groups, bal, fo, ostAssign, dirCalc };
}

/**
 * «Расчётный выпуск» направления за ПЕРЕСЕЧЕНИЕ (033/REQ-1):
 * (ΣЗапуск − ΣБрак_рабочий) + Остатки + ΣЕщеЗаяв по месяцам окна, где у базиса
 * есть плановые строки (basis_plan читается уже по окну). БЕЗ переносов —
 * одной суммой. Пересечения нет (базиса нет/пуст) → null («—», как «Изм от»).
 * Паритет — через dirCalc витрины (общие фикстуры): сервер «Расчётный выпуск»
 * не материализует (снимок сверки пишет группы), это чисто экранные числа.
 */
export function releaseOutput(
  per: DirMonthCalc[] | undefined,
  months: MonthKey[],
  basisMonths: ReadonlySet<MonthKey>,
): number | null {
  if (basisMonths.size === 0) return null;
  if (per == null) return 0;
  let sum = 0;
  for (let mi = 0; mi < months.length; mi++) {
    if (!basisMonths.has(months[mi])) continue;
    const d = per[mi];
    if (d) sum += (d.zap ?? 0) - d.brak + (d.ost ?? 0) + d.ez;
  }
  return r2(sum);
}

/** Σ ПланНовый строк направления за ПЕРЕСЕЧЕНИЕ (033/REQ-2, Δзаказов).
 *
 * Точный порт серверной `release_orders` (`formulas.py`; паритет — общая
 * фикстура 033): по строкам направления суммируются ПН месяцев, где у
 * базиса есть плановые строки. Пересечения нет caller не допускает, сумма
 * по пустому фильтру — 0.
 */
export function releaseOrders(
  rowCalc: ReadonlyMap<string, RowMonthCalc[]>,
  direction: string,
  months: MonthKey[],
  basisMonths: ReadonlySet<MonthKey>,
): number {
  let sum = 0;
  for (const [key, per] of rowCalc) {
    if (key.slice(0, key.indexOf("|")) !== direction) continue;
    for (let mi = 0; mi < months.length; mi++) {
      if (basisMonths.has(months[mi])) sum += per[mi].pn;
    }
  }
  return r2(sum);
}

/** «Изм ПВ» (033/REQ-5): Σ(ПВ_тек − «Итого»-строки базиса) за ПЕРЕСЕЧЕНИЕ.
 *
 * По образцу `izd` (CmpTable): базисная сторона — «Итого»-строки базиса
 * (bp, model.ts:145-150 — сумма mass_g строк PP_SENTINEL по группе+месяцу;
 * месяца нет в bp — 0). Пересечения нет (базис не выбран / строк нет) —
 * null («—» на экране, как «Изм от»); строки группы нет — минус bp.
 */
export function pvChange(
  per: readonly (GroupMonthCalc | undefined)[] | undefined,
  bp: ReadonlyMap<MonthKey, number>,
  months: MonthKey[],
  basisMonths: ReadonlySet<MonthKey>,
): number | null {
  if (basisMonths.size === 0) return null;
  let sum = 0;
  for (let mi = 0; mi < months.length; mi++) {
    if (!basisMonths.has(months[mi])) continue;
    const d = per?.[mi];
    if (d) sum += d.pv;
    sum -= bp.get(months[mi]) ?? 0;
  }
  return r2(sum);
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

/** Черновик переноса из редактора: знаковая масса + состав в комментарии
 *  (033/П.6: минус = обратный перенос X+1 → X). Итог 0 — не пишется. */
export function buildTransferDraft(base: number, delta: number): {
  mass: number;
  comp: string;
} | null {
  const mass = r2(base + delta);
  if (mass === 0) return null;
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

// Месячная сетка экрана «План выпуска»: ключи «ГГГГ-ММ-01» (первый день месяца, ISO —
// контракт GET /planning/release-plan), подписи ru-RU и арифметика месяцев.

export type MonthKey = string;

const RU_FULL = [
  "Январь",
  "Февраль",
  "Март",
  "Апрель",
  "Май",
  "Июнь",
  "Июль",
  "Август",
  "Сентябрь",
  "Октябрь",
  "Ноябрь",
  "Декабрь",
];
const RU_SHORT = [
  "янв",
  "фев",
  "мар",
  "апр",
  "май",
  "июн",
  "июл",
  "авг",
  "сен",
  "окт",
  "ноя",
  "дек",
];

export interface MonthMeta {
  key: MonthKey;
  /** «Декабрь 2026». */
  label: string;
  /** «дек.26». */
  short: string;
}

/** «2026-12-01» → { label: «Декабрь 2026», short: «дек.26» }. */
export function monthMeta(key: MonthKey): MonthMeta {
  const year = key.slice(0, 4);
  const m = Number(key.slice(5, 7)) - 1;
  return { key, label: `${RU_FULL[m]} ${year}`, short: `${RU_SHORT[m]}.${year.slice(2)}` };
}

/** «на 19.11» — дата слепка (только дата, для одномоментных колонок). */
export function dateShort(iso: string): string {
  const [y, m, d] = iso.slice(0, 10).split("-");
  return `${d}.${m}.${y.slice(2)}`;
}

/** Дата (ISO datetime) → «19.11.2026 09:40» для чипов и шапок. */
export function dateTimeShort(iso: string): string {
  const date = iso.slice(0, 10).split("-");
  return `${date[2]}.${date[1]}.${date[0]} ${iso.slice(11, 16)}`;
}

/** Ключ текущего месяца («сегодня»). */
export function currentMonthKey(now = new Date()): MonthKey {
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-01`;
}

/** Месяц со сдвигом: addMonths("2026-12-01", 1) → "2027-01-01". */
export function addMonths(key: MonthKey, delta: number): MonthKey {
  const y = Number(key.slice(0, 4));
  const m = Number(key.slice(5, 7)) - 1 + delta;
  const year = y + Math.floor(m / 12);
  const month = ((m % 12) + 12) % 12;
  return `${year}-${String(month + 1).padStart(2, "0")}-01`;
}

/** Сравнение месяцев: < 0 — a раньше b. */
export function compareMonths(a: MonthKey, b: MonthKey): number {
  return a < b ? -1 : a > b ? 1 : 0;
}

/**
 * Перезаказ (030/П.3): месяц X+1 для пары черновиков — обязан быть в окне и
 * ОТКРЫТ (замок). key = null — X+1 вне окна (последний месяц или разрыв);
 * open = false — в окне, но закрыт. Кнопка ⟲ показывается только при
 * key != null && open (иначе маркер-подсказка, таблица заказов).
 */
export function nextMonthInWindow(
  months: MonthKey[],
  locks: boolean[],
  mi: number,
): { key: MonthKey | null; open: boolean } {
  const next = addMonths(months[mi], 1);
  const idx = months.indexOf(next);
  return { key: idx >= 0 ? next : null, open: idx >= 0 && locks[idx] };
}

/**
 * Замки по умолчанию: месяц сегодня и раньше — закрыт, будущие — открыты
 * (прототип 023: окт/ноя закрыты при «сегодня» 19.11 — месяц материализуется
 * к середине). Замок ручной: это лишь стартовое состояние (ФД §6).
 */
export function defaultLocks(months: MonthKey[], now = new Date()): boolean[] {
  const cur = currentMonthKey(now);
  return months.map((m) => compareMonths(m, cur) > 0);
}

/** Дефолт окна (В1, живая приёмка 26.11): месяц начала — прошлый месяц
 *  (окно данных = прошлый + 3 = текущий + 2). */
export function defaultWindowStart(now = new Date()): MonthKey {
  return addMonths(currentMonthKey(now), -1);
}

/** Видимые колонки по умолчанию (В1): месяцы от текущего включительно
 *  (текущий + 2 при дефолтном окне; прошлый месяц — в данных, без колонки);
 *  окно целиком в прошлом — последний месяц окна. */
export function defaultVisibleMonths(months: MonthKey[], now = new Date()): number[] {
  const cur = currentMonthKey(now);
  const fromCur = months.map((_, i) => i).filter((i) => months[i] >= cur);
  if (fromCur.length) return fromCur;
  return months.length ? [months.length - 1] : [];
}

// Адаптер снимка операндов (GET /planning/release-plan) → вход формул витрины
// (REQ-3): факты по видам ФД §2, действующие declared-входы, базис и годовой планы.
//
// НЕСОВМЕСТИМОСТЬ ОСЕЙ, которую адаптер сглаживает (задокументирована в П.2 брифа 024):
// факты несут ИМЕНА направлений витрины (PQ-переработка channel), а declared-входы и
// строки планов — КОДЫ справочника dict_plan_direction. Соответствие — предмет
// владельца: GET коды проходит как есть и отображение не изобретает. Экран несёт
// каноническую таблицу до решения; «Остатки Выст» ↔ «ОСП» — открытая пара
// (канон PQ не даёт однозначного кода) — вопрос владельцу, не молчаливое решение.

import type {
  DeclaredCorrectionItem,
  DeclaredTransferItem,
  FactItem,
  PlanRowItem,
  ReleasePlanSnapshot,
} from "../api";
import {
  computeAll,
  correctionValue,
  type DirGroupInput,
  type ManualInputs,
  type OrdersMonthInput,
  type OrdersRowInput,
  type ScreenInput,
  type Vitrine,
} from "./formulas.ts";
import { compareMonths } from "./months.ts";
import { effectiveManual, type Drafts } from "./drafts.ts";

/** Группы, скрытые из всех таблиц, экспорта, ИТОГО и балансов (В4, ФД §7):
 *  00000, «_Комплектующие» (00008), «Услуги» (00009). Экспорт — тест литералов
 *  паритета с серверной константой (vitrine.py HIDDEN_GROUPS). */
export const HIDDEN_GROUPS = new Set(["00000", "00008", "00009"]);

/** Направления «Остатки…» (031/П.1): столбец «ЗяУтв» таблицы заказов = ΣФактПлан −
 *  ΣФактБрак той же клетки — «точно как в запросе» (PQ А3, PowerQuery.txt:21-27;
 *  метка столбца — из брифа, сам PQ пишет вид «ЗаяУтв»). Строки заявок вида
 *  «ЗаяУтв»/«ЗаяУтвД» этих направлений НЕ читаются (PQ А1 их исключает).
 *  Значение — дубликат серверной константы OST_DIRECTION_NAMES (vitrine.py):
 *  паритет держит тест литералов. */
export const OST_DIRECTIONS = new Set(["Остатки Выст", "Остатки ОСП"]);

/** Сентинел «Итого» планов (OUTPUT_SENTINEL сервера, `screen_version.py`):
 *  агрегат, не строка плана заказов — в критерии «базис пуст в окне» не считается. */
const PP_SENTINEL = "Итого";

/** Витрина (имя PQ) → код dict_plan_direction — для записи входов (Р-8). */
const VITRINE_TO_CODE: Record<string, string> = {
  "Клиенты ВЭД": "ВЭД",
  "Клиенты Сетевики": "Сети",
  "Клиенты ОСП": "ОПТ заявки",
  "Розница": "Розница",
  "Е-ком": "Е-ком",
  "Казахстан": "Казахстан",
  "Остатки ОСП": "ОПТ остатки", // миграция 0003: «Остатки ОСП» → «ОПТ остатки»
  // 028/П.2 (глоссарий v8, чек-лист п.37): пара закрыта — «Остатки Выст» →
  // «Выставка» (новый код справочника, миграция 0019). До v8 — открытая пара → «ОСП».
  "Остатки Выст": "Выставка",
};

/** Код dict_plan_direction → имя направления витрины (обратный канон). */
export const CODE_TO_VITRINE: Record<string, string> = Object.fromEntries(
  Object.entries(VITRINE_TO_CODE).map(([name, code]) => [code, name]),
);

/** Имя витрины → код справочника (запись входов); null — кода нет, правка блокируется. */
export function vitrineDirectionCode(name: string): string | null {
  return VITRINE_TO_CODE[name] ?? null;
}

function factIndex(facts: FactItem[]): Map<string, number> {
  const map = new Map<string, number>();
  for (const f of facts) {
    const key = `${f.direction}|${f.analytic_group_code}|${f.period}|${f.source_code}`;
    map.set(key, (map.get(key) ?? 0) + Number(f.mass_g));
  }
  return map;
}

function planIndex(rows: PlanRowItem[]): Map<string, number> {
  const map = new Map<string, number>();
  for (const r of rows) {
    const key = `${r.direction_code}|${r.analytic_group_code}|${r.period}`;
    map.set(key, (map.get(key) ?? 0) + Number(r.mass_g));
  }
  return map;
}

/** Модель экрана: вход формул + справочники + сохранённые входы (черновики — сверху). */
export interface ScreenModel {
  months: string[];
  /** Вход computeAll (REQ-4). */
  input: ScreenInput;
  /** Действующие declared-входы (снимок): корректировки + переносы. */
  savedManual: ManualInputs;
  /** Направления витрины в порядке показа (канон directions, затем прочие по алфавиту). */
  dirOrder: string[];
  /** Группы в порядке показа: золото (по коду), затем серебро. */
  goldGroups: string[];
  silverGroups: string[];
  /** код → имя группы. */
  groupName: Map<string, string>;
  /** код → металл («Золото»/«Серебро») — производный имени (PQ). */
  groupMetal: Map<string, string>;
  /** В6/П.5: «План прошлый» = годовой ФП (нет базисной версии) — тег и фон клеток. */
  ppFromAnnual: boolean;
  /** Снимок операндов как получен (для экспорта и записи: capture_id, load_batch_id). */
  snapshot: ReleasePlanSnapshot;
}

/**
 * Единственный классификатор металла на экране (038/К1, П.2): золото = металл не
 * «Серебро». Металл приходит из снимка (`groups[].metal` = серверный `metal_of`,
 * производный имени группы), скрытые группы строк не порождают. Его зовут фильтр
 * строк таблицы заказов, итоги направления (`directionTotals` через `input.gold`),
 * блок «Выпуск» и Excel — одного классификатора на фильтр, итоги и выгрузку.
 */
export function isGoldGroup(model: Pick<ScreenModel, "groupMetal">, group: string): boolean {
  return model.groupMetal.get(group) !== "Серебро";
}

/** Сборка модели из снимка. */
export function buildScreenModel(snapshot: ReleasePlanSnapshot): ScreenModel {
  const months = snapshot.window;
  const facts = factIndex(snapshot.facts);
  const basis = planIndex(snapshot.basis_plan);
  const annual = planIndex(snapshot.annual_plan);
  // В6/П.5: нет базисной версии → «План прошлый» = годовой ФП (annual_plan
  // снимка) с подсветкой происхождения; месяцы без ГФП — NULL («—», пометка).
  // 030/П.8 (backlog 239, REQ-8): фронт ПОВТОРЯЕТ СЕРВЕР (эталон): базис выбран,
  // но в окне пуст → тоже годовой — `screen_version.load_operands` молча берёт
  // годовой, фронт до этого показывал пусто (записанная версия ≠ предпросмотр).
  // Пустота — серверное правило `_plan_prev_totals`: сентинел «Итого» — не
  // операнд плана заказов (basis_plan снимка его НЕ исключает).
  const ppFromAnnual =
    snapshot.basis.selected == null ||
    snapshot.basis_plan.every((r) => r.direction_code === PP_SENTINEL);
  const ppPlan = ppFromAnnual ? annual : basis;
  // 028/П.8 (REQ-8): «Итого»-строки базиса — ПЛАН ВЫПУСКА, отдельный индекс от
  // planPrev (план заказов по направлениям): «Изм от "дата"» = ОПЕР − Σ этих
  // строк группы, не Σ план-прошлых строк (смешение разрезов, живой кейс 07.12:
  // группа 00001 — 16334.16 − 15831.98 = 502.18, было −3933.79). Только
  // basis_plan (при ГФП-фолбэке «Изм от» пуст целиком — даты базиса нет).
  const basisTotal = new Map<string, number>();
  for (const r of snapshot.basis_plan) {
    if (r.direction_code !== PP_SENTINEL) continue;
    const key = `${r.analytic_group_code}|${r.period}`;
    basisTotal.set(key, (basisTotal.get(key) ?? 0) + Number(r.mass_g));
  }

  const groupName = new Map(snapshot.groups.map((g) => [g.code, g.name]));
  const groupMetal = new Map(snapshot.groups.map((g) => [g.code, g.metal]));

  // Порядок направлений: канон directions, затем неизвестные витрине — по алфавиту.
  const known = snapshot.directions.map((d) => d.name);
  const seen = new Set<string>();
  const dirOrder: string[] = [];
  for (const name of known) {
    if (!seen.has(name)) {
      seen.add(name);
      dirOrder.push(name);
    }
  }
  for (const f of snapshot.facts) {
    const rowKinds = f.source_code !== "ФактПлан" && f.source_code !== "ФактБрак";
    if (!rowKinds) continue;
    if (!seen.has(f.direction)) {
      seen.add(f.direction);
      dirOrder.push(f.direction);
    }
  }
  const rest = dirOrder.splice(known.length);
  rest.sort();
  dirOrder.push(...rest);

  // Группы: золото по коду, затем серебро (порядок строк стр. 1/2 и ИТОГО стр. 2).
  // 00000/_Комплектующие/Услуги — скрыты (В4): не входят ни в таблицы, ни в ИТОГО.
  const goldGroups: string[] = [];
  const silverGroups: string[] = [];
  for (const g of snapshot.groups) {
    if (HIDDEN_GROUPS.has(g.code)) continue;
    if (isGoldGroup({ groupMetal }, g.code)) goldGroups.push(g.code);
    else silverGroups.push(g.code);
  }

  // Строки заказов: пары (направление × группа) из фактов ∪ плана «План прошлый»
  // (базис, при его отсутствии — годовой, В6/П.5) ∪ входов (вход на строке без
  // фактов — строка остаётся видимой). Групповые виды (ФактПлан/ФактБрак) строк
  // не порождают — КРОМЕ «Остатков…» (031/П.1): запуск/брак этих направлений —
  // строчные виды, пары создают именно они. Фронт повторяет сервер
  // (screen_version.load_operands: заявка «ЗяУтв» «Остатков» — skip целиком).
  const pairs = new Map<string, { direction: string; group: string }>();
  const addPair = (direction: string, group: string) => {
    if (HIDDEN_GROUPS.has(group)) return; // скрытые группы строк не порождают (В4)
    const key = `${direction}|${group}`;
    if (!pairs.has(key)) pairs.set(key, { direction, group });
  };
  for (const f of snapshot.facts) {
    // 031/П.1: заявка «ЗаяУтв» «Остатков…» — НЕ строка и НЕ столбец (PQ А1:18
    // исключает Выст/ОСП из заявок; PQ А3:27 их «ЗаяУтв» — производная запуска
    // минус брака). Вид регистра — «ЗаяУтв» (в PQ «ЗяУтв» нет вовсе — метка
    // столбца из брифа): сервер пропускает её целиком, фронт — тем же правилом.
    if (OST_DIRECTIONS.has(f.direction) && f.source_code === "ЗаяУтв") continue;
    const groupKind = f.source_code === "ФактПлан" || f.source_code === "ФактБрак";
    if (groupKind && !OST_DIRECTIONS.has(f.direction)) continue;
    addPair(f.direction, f.analytic_group_code);
  }
  for (const [key] of ppPlan) {
    const [code, group] = key.split("|");
    addPair(CODE_TO_VITRINE[code] ?? code, group);
  }
  const declaredRows: DeclaredCorrectionItem[] = snapshot.declared_current;
  const declaredTransfers: DeclaredTransferItem[] = snapshot.transfers;
  for (const c of declaredRows) {
    addPair(CODE_TO_VITRINE[c.direction_code] ?? c.direction_code, c.analytic_group_code);
  }
  // Переносы — групповые (блок Б), направление строки не порождают.

  // Строки в порядке направлений, внутри — по коду группы.
  const rowList: OrdersRowInput[] = [];
  for (const direction of dirOrder) {
    const ofDir = [...pairs.values()]
      .filter((p) => p.direction === direction)
      .sort((a, b) => compareMonths(a.group, b.group));
    for (const p of ofDir) {
      // ЗаяНеСогл — срез на дату: в регистре вид по периодам, витрина берёт одну
      // цифру на строку — сумма фактов окна (обычно слепок несёт один месяц вида).
      let nesogl: number | null = null;
      for (const m of months) {
        const v = facts.get(`${direction}|${p.group}|${m}|ЗаяНеСогл`);
        if (v != null) nesogl = (nesogl ?? 0) + v;
      }
      const monthsData: Partial<Record<string, OrdersMonthInput>> = {};
      for (const m of months) {
        // 031/П.1: «ЗяУтв» «Остатков…» = ΣФактПлан − ΣФактБрак клетки (PQ А3) —
        // фронт ПОВТОРЯЕТ СЕРВЕР (load_operands): заявки «ЗаяУтв»/«ЗаяУтвД»
        // этих направлений не читаются (в столбец не входят); нет ни запуска,
        // ни брака — NULL («—»).
        let zu: number | null;
        let zud: number | null;
        if (OST_DIRECTIONS.has(direction)) {
          const zap = facts.get(`${direction}|${p.group}|${m}|ФактПлан`);
          const brak = facts.get(`${direction}|${p.group}|${m}|ФактБрак`);
          zu = zap == null && brak == null ? null : (zap ?? 0) - (brak ?? 0);
          zud = null;
        } else {
          zu = facts.get(`${direction}|${p.group}|${m}|ЗаяУтв`) ?? null;
          zud = facts.get(`${direction}|${p.group}|${m}|ЗаяУтвД`) ?? null;
        }
        const code = VITRINE_TO_CODE[direction] ?? direction;
        monthsData[m] = {
          planPrev: ppPlan.get(`${code}|${p.group}|${m}`) ?? null,
          zayaUtv: zu,
          zayaUtvD: zud,
          ost: facts.get(`${direction}|${p.group}|${m}|Остатки`) ?? null,
        };
      }
      rowList.push({ direction, group: p.group, nesogl, months: monthsData });
    }
  }

  // Группы: запущено/брак — суммы фактов по группам; годовой — суммы строк плана.
  const groupInputs = [...goldGroups, ...silverGroups].map((group) => {
    const monthsData: Partial<
      Record<string, { zap: number | null; brak: number | null; god: number | null; bp: number | null }>
    > = {};
    for (const m of months) {
      let zap: number | null = null;
      let brak: number | null = null;
      for (const direction of dirOrder) {
        const z = facts.get(`${direction}|${group}|${m}|ФактПлан`);
        const b = facts.get(`${direction}|${group}|${m}|ФактБрак`);
        if (z != null) zap = (zap ?? 0) + z;
        if (b != null) brak = (brak ?? 0) + b;
      }
      let god: number | null = null;
      for (const [key, mass] of annual) {
        const [, g, period] = key.split("|");
        if (g === group && period === m) god = (god ?? 0) + mass;
      }
      // 028/П.8: bp — «Итого»-строка базиса (план выпуска), не Σ planPrev.
      const bp = basisTotal.get(`${group}|${m}`) ?? null;
      monthsData[m] = { zap, brak, god, bp };
    }
    return { group, months: monthsData };
  });

  const savedManual: ManualInputs = {
    corrections: declaredRows.map((c) => ({
      direction: CODE_TO_VITRINE[c.direction_code] ?? c.direction_code,
      group: c.analytic_group_code,
      month: c.period,
      value: Number(c.mass_g),
    })),
    transfers: declaredTransfers.map((t) => ({
      group: t.analytic_group_code,
      from: t.request_period, // Р-8: request_period = X (исходящий)
      to: t.period, // period = X+1 (приходящий)
      mass: Number(t.mass_g),
    })),
  };

  // 033/REQ-1: пары (направление × группа) с запуском/браком фактов —
  // направленческий разрез «Расчётного выпуска» (тот же факт-индекс, что
  // питает группы; сервер собирает пары тем же правилом — load_operands).
  const dirGroups: DirGroupInput[] = [];
  for (const f of snapshot.facts) {
    if (f.source_code !== "ФактПлан" && f.source_code !== "ФактБрак") continue;
    if (HIDDEN_GROUPS.has(f.analytic_group_code)) continue;
    let pair = dirGroups.find(
      (dg) => dg.direction === f.direction && dg.group === f.analytic_group_code,
    );
    if (pair == null) {
      pair = { direction: f.direction, group: f.analytic_group_code, months: {} };
      dirGroups.push(pair);
    }
    const cur = pair.months[f.period] ?? { zap: null, brak: null };
    pair.months[f.period] =
      f.source_code === "ФактПлан"
        ? { zap: Number(f.mass_g), brak: cur.brak }
        : { zap: cur.zap, brak: Number(f.mass_g) };
  }

  // 033/REQ-4: месяц as_of слепка — закрытость месяца для рабочего значения
  // брака. Слепка нет (snapshot null) — null: рабочее = факт.
  const asOfMonth = snapshot.snapshot ? `${snapshot.snapshot.as_of.slice(0, 7)}-01` : null;

  // Золото-группы для формул — тем же классификатором, что фильтр строк и Excel:
  // справочник (после скрытия) ∪ группы пар/строк модели, чтобы `directionTotals`
  // и таблица не разошлись на группе вне справочника.
  const goldCodes = new Set<string>(goldGroups);
  for (const pair of pairs.keys()) {
    const group = pair.slice(pair.indexOf("|") + 1);
    if (isGoldGroup({ groupMetal }, group)) goldCodes.add(group);
  }

  return {
    months,
    // gold — золото-группы (после скрытия): балансы/ИТОГО без серебра (В4/П.4)
    input: {
      months,
      rows: rowList,
      groups: groupInputs,
      gold: [...goldCodes],
      dirGroups,
      // 033/REQ-3: справочник «% планового брака» — из снимка (review к.1:
      // прежде было жёстко {} — ставки не доходили до экрана). Код группы →
      // число; отсутствие записи = 0% (NULL-политика). Тот же справочник,
      // что читает load_operands сервера, — «экран = запись».
      scrapRates: Object.fromEntries(
        Object.entries(snapshot.scrap_rates).map(([code, rate]) => [code, Number(rate)]),
      ),
      asOfMonth,
    },
    savedManual,
    dirOrder,
    goldGroups,
    silverGroups,
    groupName,
    groupMetal,
    ppFromAnnual,
    snapshot,
  };
}

/** Витрина экрана: сохранённые входы + черновики поверх (черновики после — перекрывают).
 *  ostAssign — месяц отнесения остатков (В2): вся сумма входит в pv только этого месяца. */
export function computeVitrine(
  model: ScreenModel,
  drafts: Drafts,
  locks: boolean[],
  ostAssign: string | null = null,
): Vitrine {
  return computeAll(model.input, effectiveManual(model.savedManual, drafts), locks, ostAssign);
}

/** Действующее значение ключа черновика: базовое (снимок) либо черновик. */
export function draftBase(
  model: ScreenModel,
  direction: string,
  group: string,
  month: string,
): number | null {
  return correctionValue(model.savedManual, direction, group, month)?.value ?? null;
}

/** Итоговая ширина/высота и геометрия таблиц витрины — общий модуль для таблиц П.2. */
export function metalOf(model: ScreenModel, group: string): "Au" | "Ag" {
  return isGoldGroup(model, group) ? "Au" : "Ag";
}

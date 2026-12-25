// DEV-ONLY мок слоя данных экрана (бриф 024: «мок на основе прототипа допустим для
// локальной проверки, в прод не попадает»). Порт детерминированных фикстур
// прототипа 023 (LCG-генератор, кейсы недобора M0/перезаказа, семена входов) на
// контракт GET /planning/release-plan. Загружается ТОЛЬКО в dev (import.meta.env.DEV,
// вырезается сборкой) и ТОЛЬКО по флагу localStorage «fp_mock_screen=1».
//
// Запуск: `cd web && npm run dev`, в консоли браузера
//   localStorage.setItem('fp_mock_screen', '1') и перезагрузка.
// В6/П.5 (окно 025): localStorage.setItem('fp_mock_no_basis', '1') — снимок без
// базисной версии (как в бою 26.11): «План прошлый» = годовой ФП с подсветкой.

import type {
  DeclaredAuditItem,
  DeclaredCorrectionItem,
  DeclaredTransferItem,
  FactItem,
  PlanRowItem,
  ReleasePlanSnapshot,
} from "../api";
import { addMonths, currentMonthKey } from "./months";
import { r2 } from "./formulas";

type Rnd = () => number;

function lcg(seed: number): Rnd {
  let s = seed >>> 0;
  return () => {
    s = (s * 1664525 + 1013904223) >>> 0;
    return s / 4294967296;
  };
}

const DIR_META = [
  { name: "Клиенты ВЭД", code: "ВЭД", silver: ["00007"], davalka: true },
  { name: "Казахстан", code: "Казахстан", silver: [], davalka: true },
  { name: "Клиенты ОСП", code: "ОПТ заявки", silver: ["00007"], davalka: true },
  { name: "Клиенты Сетевики", code: "Сети", silver: [], davalka: true },
  { name: "Остатки Выст", code: "ОСП", silver: ["00007"], davalka: false },
  { name: "Остатки ОСП", code: "ОПТ остатки", silver: ["00006", "00007"], davalka: true },
  { name: "Е-ком", code: "Е-ком", silver: ["00006", "00007"], davalka: false },
  { name: "Розница", code: "Розница", silver: ["00006", "00010", "00007"], davalka: false },
];

const GOLD: [string, string][] = [
  ["00001", "Бриллианты"],
  ["00002", "Массовка"],
  ["00003", "Обручалка - бескаменка"],
  ["00004", "Обручальные кольца с брил"],
  ["00005", "Цепи"],
];
const SILVER: [string, string][] = [
  ["00006", "Серебро"],
  ["00007", "Серебро цепи"],
  ["00010", "Серебро акция"],
  ["00375", "375 проба"],
];

// Скрытые группы (В4): есть в слепке (как в бою), но не видны нигде —
// модель вырезает их из таблиц/экспорта/ИТОГО/балансов (model.ts, HIDDEN_GROUPS).
const HIDDEN: [string, string][] = [
  ["00000", "Прочее"],
  ["00008", "_Комплектующие"],
  ["00009", "Услуги"],
];

const MAG: Record<string, [number, number]> = {
  "00001": [8000, 45000],
  "00002": [120000, 350000],
  "00003": [90000, 260000],
  "00004": [2000, 18000],
  "00005": [60000, 300000],
  "00006": [40000, 160000],
  "00010": [5000, 60000],
  "00007": [10000, 90000],
  "00375": [15000, 80000],
  "00000": [5000, 60000],
  "00008": [3000, 40000],
  "00009": [2000, 30000],
};

interface MockRow {
  dir: string;
  code: string;
  group: string;
  isSilver: boolean;
  planPrev: number[];
  zayaUtv: number[];
  zayaUtvD: number[];
  ost: (number | null)[];
  nesogl: number | null;
}

/** Снимок операндов на окно от месяца `start` (по умолчанию — текущий); id 102 —
 *  демо-версия базиса v2 (−3 % на открытых месяцах). */
export function mockReleasePlan(params: { start?: string; horizon?: number; basis_batch_id?: number } = {}): ReleasePlanSnapshot {
  const rnd = lcg(20261117);
  const start = params.start ?? addMonths(currentMonthKey(), -1); // окно по умолчанию — с прошлого месяца (В1, синхронно с боем)
  const months = [0, 1, 2, 3].map((d) => addMonths(start, d));
  const cur = months[1]; // «сегодня» — второй месяц окна (аналог ноя в прототипе)

  const rows: MockRow[] = [];
  for (const meta of DIR_META) {
    const groups = [
      ...GOLD,
      ...SILVER.filter(([code]) => meta.silver.includes(code)),
      // скрытые группы — в фактах двух направлений (как в бою; экран их не покажет)
      ...(meta.code === "ВЭД" || meta.code === "Розница" ? HIDDEN : []),
    ];
    for (const [gcode] of groups) {
      const base = MAG[gcode][0] + rnd() * (MAG[gcode][1] - MAG[gcode][0]);
      const dirF = 0.55 + rnd() * 1.35;
      const season = [0.8 + rnd() * 0.25, 1.0 + rnd() * 0.3, 0.9 + rnd() * 0.3, 0.5 + rnd() * 0.35];
      const isSilver = gcode.startsWith("00") && SILVER.some(([c]) => c === gcode);
      const row: MockRow = {
        dir: meta.name,
        code: meta.code,
        group: gcode,
        isSilver,
        planPrev: [],
        zayaUtv: [],
        zayaUtvD: [],
        ost: [],
        nesogl: null,
      };
      let shortNov = 0;
      for (let m = 0; m < 4; m++) {
        const pp = r2(base * dirF * season[m]);
        row.planPrev.push(pp);
        if (m === 0) row.zayaUtv.push(pp); // закрыт и материализован
        else if (m === 1) {
          // кейс недобора M0: ЗаяУтв(ноя) < ПланПрошлый(ноя) — вливается в M1
          if (!isSilver && rnd() < 0.6) {
            shortNov = r2(pp * (0.08 + rnd() * 0.16));
            row.zayaUtv.push(r2(pp - shortNov));
          } else row.zayaUtv.push(pp);
        } else if (m === 2) {
          // кейс перезаказа: ЗаяУтв(дек) > ПланПрошлый(дек) → ЕщеЗаяв < 0
          if (shortNov === 0 && !isSilver && rnd() < 0.22) {
            row.zayaUtv.push(r2(pp * (1.05 + rnd() * 0.12)));
          } else row.zayaUtv.push(r2(pp * (0.25 + rnd() * 0.3)));
        } else row.zayaUtv.push(r2(pp * rnd() * 0.1));
        // остатки к запуску — в трёх месяцах слепка (ноя/дек/янв — как в бою,
        // слепок 47; В2: единая сумма за весь слепок, назначается месяц отнесения)
        row.ost.push(
          m === 1
            ? r2(row.planPrev[1] * (0.04 + rnd() * 0.1))
            : m === 2
              ? r2(row.planPrev[2] * (0.08 + rnd() * 0.22))
              : m === 3
                ? r2(row.planPrev[3] * (0.03 + rnd() * 0.12))
                : null,
        );
        row.zayaUtvD.push(meta.davalka ? r2(row.zayaUtv[m] * (0.25 + rnd() * 0.1)) : 0);
      }
      if (rnd() < 0.3) row.nesogl = r2(row.planPrev[2] * (0.01 + rnd() * 0.05));
      rows.push(row);
    }
  }

  const allGroups = [...GOLD, ...SILVER];

  // Пример владельца: остаток заявки Бриллиантов за дек = 46 681,06 (⟲ редактора).
  const brill = rows.find((r) => r.group === "00001")!;
  brill.ost[2] = 46681.06;

  const facts: FactItem[] = [];
  const push = (direction: string, group: string, period: string, source_code: string, mass: number) => {
    if (mass !== 0) {
      facts.push({ direction, analytic_group_code: group, period, source_code, mass_g: mass.toFixed(3) });
    }
  };
  // 031/П.1: факты запуска/брака — ПО НАПРАВЛЕНИЯМ, как в реальном слепке PQ
  // (строка ФактПлан/ФактБрак несёт канал): входят в «Запущено/Брак» групп
  // (блок Б — суммы по направлениям) и у «Остатков…» — в столбец ЗяУтв
  // (= запуск − брак, PQ А3). Заявки «ЗаяУтв»/«ЗаяУтвД» этих направлений не
  // читаются — не пушатся вовсе (прежде шли агрегатом «—», который группы
  // не читали: dirOrder без «—», zap/brak блока Б в демо были пусты).
  const OST_DEMO = new Set(["Остатки Выст", "Остатки ОСП"]);
  for (const r of rows) {
    const ostDir = OST_DEMO.has(r.dir);
    for (let m = 0; m < 4; m++) {
      if (!ostDir) {
        push(r.dir, r.group, months[m], "ЗаяУтв", r.zayaUtv[m]);
        push(r.dir, r.group, months[m], "ЗаяУтвД", r.zayaUtvD[m]);
      }
      const share = m <= 1 ? 0.86 + rnd() * 0.12 : m === 2 ? 0.8 + rnd() * 0.15 : 0.6 + rnd() * 0.2;
      const z = r2(r.zayaUtv[m] * share);
      push(r.dir, r.group, months[m], "ФактПлан", z);
      push(r.dir, r.group, months[m], "ФактБрак", m === 3 ? 0 : r2(z * (0.005 + rnd() * 0.015)));
      if (r.ost[m] != null) push(r.dir, r.group, months[m], "Остатки", r.ost[m]!);
    }
    if (r.nesogl != null) push(r.dir, r.group, cur, "ЗаяНеСогл", r.nesogl);
  }
  facts.sort((a, b) =>
    [a.direction, a.analytic_group_code, a.period, a.source_code].join("|").localeCompare(
      [b.direction, b.analytic_group_code, b.period, b.source_code].join("|"),
    ),
  );

  // Базис v3 (текущий) и v2 (−3 % на открытых месяцах — демо-вариация).
  const basisPlan: PlanRowItem[] = [];
  const basisPlanV2: PlanRowItem[] = [];
  for (const r of rows) {
    for (let m = 0; m < 4; m++) {
      basisPlan.push({
        direction_code: r.code,
        analytic_group_code: r.group,
        period: months[m],
        mass_g: r.planPrev[m].toFixed(2),
      });
      basisPlanV2.push({
        direction_code: r.code,
        analytic_group_code: r.group,
        period: months[m],
        mass_g: r2(m >= 2 ? r.planPrev[m] * 0.97 : r.planPrev[m]).toFixed(2),
      });
    }
  }
  // ГФП (annual_plan) — как в бою (слепок живого контура): разрез направление ×
  // группа (коды справочника, как у базиса), направления без «Остатки Выст»
  // (живой ГФП-2026 канал «Выст» не несёт), только золото-группы, месяцы 0..2 —
  // последнего месяца окна в ГФП нет (В6: пусто с пометкой).
  // 031/П.2: годовые ПО ГОДАМ окна — переходящее окно (ноя.26…фев.27) несёт
  // годовой-2026 для 2026-месяцев и годовой-2027 для 2027-месяцев; снимок
  // отдаёт annual_batches списком по годам и единый annual_plan (строки обоих
  // годов; окно режет их по месяцам — _plan_sums сервера).
  const annualDirs = new Set(DIR_META.filter((d) => d.code !== "ОСП").map((d) => d.code));
  const annualPlan: PlanRowItem[] = [];
  const annualYears = new Set<string>();
  for (const r of rows) {
    if (!annualDirs.has(r.code) || r.isSilver) continue;
    for (let m = 0; m < 3; m++) {
      annualYears.add(months[m].slice(0, 4));
      annualPlan.push({
        direction_code: r.code,
        analytic_group_code: r.group,
        period: months[m],
        mass_g: r2(r.planPrev[m] * (0.88 + rnd() * 0.24)).toFixed(2),
      });
    }
  }

  // batch_id строк — батчи-источники действующих значений (снимок 027, П.5:
  // набор входов версии и откаты): мок держит три демо-пачки.
  const corrections: DeclaredCorrectionItem[] = [
    {
      batch_id: 601,
      direction_code: "Сети",
      analytic_group_code: "00002",
      period: months[2],
      mass_g: "-12000.000",
    },
    {
      batch_id: 601,
      direction_code: "Розница",
      analytic_group_code: "00005",
      period: months[3],
      mass_g: "8500.000",
    },
  ];
  const transfers: DeclaredTransferItem[] = [
    // Перенос — групповая правка: направление словаря «Итого» (агрегатный код).
    {
      batch_id: 602,
      direction_code: "Итого",
      analytic_group_code: "00005",
      period: months[2],
      request_period: months[1],
      mass_g: "85000.000",
    },
    {
      batch_id: 603,
      direction_code: "Итого",
      analytic_group_code: "00002",
      period: months[3],
      request_period: months[2],
      mass_g: "40000.000",
    },
  ];

  // Группы справочника снимка: видимые + скрытые (скрытие — правило экрана, В4).
  const groups = [...allGroups, ...HIDDEN].map(([code, name]) => ({
    code,
    name,
    metal: SILVER.some(([c]) => c === code) ? "Серебро" : "Золото",
  }));

  const snapshot: ReleasePlanSnapshot = {
    snapshot: {
      capture_id: 412,
      as_of: `${addMonths(cur, 0).slice(0, 8)}17T09:40:00`,
      row_count: facts.length,
      grain: "summary",
    },
    // Селект слепка (окно 027, П.5): 5 последних с счётчиком планов слепка.
    captures: [
      { capture_id: 412, as_of: `${addMonths(cur, 0).slice(0, 8)}17T09:40:00`, row_count: facts.length, grain: "summary", plan_count: 2 },
      { capture_id: 411, as_of: "2026-11-10T09:40:00", row_count: 2140, grain: "summary", plan_count: 1 },
      { capture_id: 410, as_of: "2026-11-03T09:40:00", row_count: 2105, grain: "summary", plan_count: 0 },
      { capture_id: 409, as_of: "2026-10-27T09:40:00", row_count: 2090, grain: "summary", plan_count: 0 },
      { capture_id: 408, as_of: "2026-10-20T09:40:00", row_count: 2078, grain: "summary", plan_count: 0 },
    ],
    window: months,
    basis: {
      selected: {
        load_batch_id: 103,
        loaded_at: "2026-11-17T10:00:00",
        param_year: 2027,
        param_plan_kind: "Оперативный",
        as_of: "2026-11-05",
        source_file: "operational-103.xlsx",
        capture_id: 412,
      },
      versions: [
        {
          load_batch_id: 104,
          loaded_at: "2026-11-17T11:00:00",
          param_year: 2027,
          param_plan_kind: "Оперативный",
          as_of: "2026-11-17",
          source_file: "screen",
          capture_id: 412,
          plan_version_id: 14,
          plan_status: "draft",
          plan_identity: "plan-demo-104",
          plan_comment: "Версия из экрана после входов",
          basis_batch_id: 103,
        },
        {
          load_batch_id: 103,
          loaded_at: "2026-11-17T10:00:00",
          param_year: 2027,
          param_plan_kind: "Оперативный",
          as_of: "2026-11-05",
          source_file: "operational-103.xlsx",
          capture_id: 412,
          plan_version_id: null,
          plan_status: null,
          plan_identity: null,
          plan_comment: null,
          basis_batch_id: null,
        },
        {
          load_batch_id: 102,
          loaded_at: "2026-11-03T10:00:00",
          param_year: 2027,
          param_plan_kind: "Оперативный",
          as_of: "2026-11-03",
          source_file: "operational-102.xlsx",
          capture_id: 411,
          plan_version_id: null,
          plan_status: null,
          plan_identity: null,
          plan_comment: null,
          basis_batch_id: null,
        },
      ],
      // 034/П.2: рабочие версии ПОД эталоном 103 — список селекта «Версия»
      // (v104 — экранная запись: черновик с identity на паре (103 × 412)).
      versions_under: [
        {
          load_batch_id: 104,
          loaded_at: "2026-11-17T11:00:00",
          param_year: 2027,
          param_plan_kind: "Оперативный",
          as_of: "2026-11-17",
          source_file: "screen",
          capture_id: 412,
          plan_version_id: 14,
          plan_status: "draft",
          plan_identity: "plan-demo-104",
          plan_comment: "Версия из экрана после входов",
          basis_batch_id: 103,
        },
      ],
    },
    // 031/П.2: годовые ПО ГОДАМ окна — список по годам строк ГФП
    // (переходящее окно: оба года; годы — производные окна, не литералы).
    annual_batches: [...annualYears].sort().map((year) => ({
      load_batch_id: year === months[0].slice(0, 4) ? 201 : 203,
      loaded_at: `${year === months[0].slice(0, 4) ? "2026-01-15" : "2026-05-01"}T08:00:00`,
      param_year: Number(year),
      param_plan_kind: "Годовой",
      as_of: null,
      source_file: `annual-${year === months[0].slice(0, 4) ? "201" : "203"}.xlsx`,
      capture_id: null,
    })),
    directions: DIR_META.map((d) => ({ channel: d.code, name: d.name })),
    groups,
    facts,
    declared_current: corrections,
    transfers,
    // 032/П.3: несохранённых формирований в демо-снимке нет — индикатор скрыт
    // (живые данные даёт сервер: пары с входами вне наборов версий).
    unsaved_formations: [],
    basis_plan: basisPlan,
    // 033/REQ-2: воспроизведение базиса — серверный блок; в моке нет
    // (дельты Δвып/Δзак на экране скрыты, как «Изм от» без базиса).
    basis_repro: null,
    basis_repro_pairs: null,
    // 033/REQ-3: ставок % брака в демо-мире нет — брак = факт (0%).
    scrap_rates: {},
    annual_plan: annualPlan,
  };

  // Демо-вариация v2 (id 102): −3 % на открытых месяцах (как в прототипе).
  if (params.basis_batch_id === 102) {
    const monthsIdx = (period: string) => months.indexOf(period);
    snapshot.basis = {
      selected: snapshot.basis.versions[1],
      versions: snapshot.basis.versions,
      // 034: под эталоном 102 экранных записей нет — «Версия» покажет «новая».
      versions_under: [],
    };
    snapshot.basis_plan = snapshot.basis_plan.map((r) => ({
      ...r,
      mass_g: (Number(r.mass_g) * (monthsIdx(r.period) >= 2 ? 0.97 : 1)).toFixed(2),
    }));
  }
  // В6/П.5: демо-режим «нет базисной версии» (как в бою 26.11 — базисных версий 0):
  // localStorage «fp_mock_no_basis=1» — «План прошлый» = ГФП с подсветкой.
  if (typeof localStorage !== "undefined" && localStorage.getItem("fp_mock_no_basis") === "1") {
    snapshot.basis = { selected: null, versions: [], versions_under: [] };
    snapshot.basis_plan = [];
  }
  return snapshot;
}

/** DEV-ONLY: мок аудита declared-входов — основания сохранённых строк снимка
 *  (тултипы стр. 2 и тултипы черновиков в мок-режиме). Свежие первыми; у ключа
 *  «Сети 00002» две записи — свежая задаёт основание действующей строки. */
export function mockDeclaredAudit(monthsList: string[]): DeclaredAuditItem[] {
  const a = (i: number): string => monthsList[i] ?? addMonths(monthsList[0], i);
  const rows: DeclaredAuditItem[] = [];
  const put = (o: Omit<DeclaredAuditItem, "loaded_by"> & { who: string }): void => {
    const { who, ...rest } = o;
    rows.push({ ...rest, loaded_by: who });
  };
  put({
    batch_id: 614,
    period: a(2),
    request_period: a(2),
    direction_code: "Сети",
    analytic_group_code: "00002",
    old_mass_g: "-8000.000",
    new_mass_g: "-12000.000",
    external_ref: "Сети: приоритезация января, согласовано ПДО 18.11",
    reverts_batch_id: null,
    loaded_at: "2026-11-18T14:20:00",
    who: "ivanova",
  });
  put({
    batch_id: 612,
    period: a(2),
    request_period: a(2),
    direction_code: "Сети",
    analytic_group_code: "00002",
    old_mass_g: null,
    new_mass_g: "-8000.000",
    external_ref: "Сети: снижение Утв по письму от 12.11",
    reverts_batch_id: null,
    loaded_at: "2026-11-12T10:05:00",
    who: "ivanova",
  });
  put({
    batch_id: 615,
    period: a(3),
    request_period: a(3),
    direction_code: "Розница",
    analytic_group_code: "00005",
    old_mass_g: null,
    new_mass_g: "8500.000",
    external_ref: "Розница: акция «Ювелирный экспресс», согласовано 19.11",
    reverts_batch_id: null,
    loaded_at: "2026-11-19T09:30:00",
    who: "petrov",
  });
  put({
    batch_id: 620,
    period: a(2),
    request_period: a(1),
    direction_code: "Итого",
    analytic_group_code: "00005",
    old_mass_g: null,
    new_mass_g: "85000.000",
    external_ref: "Цепи: недовыпуск участка литья (брак форм)",
    reverts_batch_id: null,
    loaded_at: "2026-11-17T11:00:00",
    who: "pdo",
  });
  put({
    batch_id: 621,
    period: a(3),
    request_period: a(2),
    direction_code: "Итого",
    analytic_group_code: "00002",
    old_mass_g: null,
    new_mass_g: "40000.000",
    external_ref: "Массовка: перенос запуска на январь (ПДО)",
    reverts_batch_id: null,
    loaded_at: "2026-11-16T16:40:00",
    who: "pdo",
  });
  return rows;
}

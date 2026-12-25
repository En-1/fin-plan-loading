// Тесты стора черновиков (П.3 ввод): разбор числа, Q8 — замещение исходящих из
// X (приходящие не трогает), FR-031 откат сохранённого переноса, эффективные
// входы (черновик перекрывает сохранённый), основания из аудита. node:test —
// чистая логика без DOM/API (паттерн planColumns.test.ts).

import assert from "node:assert/strict";
import test from "node:test";

import {
  computeAll,
  type ManualInputs,
  type OrdersRowInput,
  type ScreenInput,
} from "./formulas.ts";
import {
  applyTransferClear,
  attachAuditBasis,
  cancelSavedTransfer,
  corrKey,
  draftCount,
  effectiveManual,
  EMPTY_DRAFTS,
  numToInput,
  parseNum,
  putCorrectionDraft,
  putReorderPair,
  putTransferDraft,
  removeCancelDraft,
  removeCorrectionDraft,
  removeOutgoingTransferDraft,
  removeTransferDraft,
  savedTransferMass,
  transferIsCancelled,
  trfKey,
} from "./drafts.ts";

const M = ["2026-11-01", "2026-12-01", "2027-01-01"] as const;

test("parseNum: пробелы/запятая/минус — число; не-число и переполнение — null", () => {
  assert.equal(parseNum("−12 000,5"), -12000.5); // типографский минус U+2212 — минус (review 033, nit)
  assert.equal(parseNum("-12 000,5"), -12000.5);
  assert.equal(parseNum("51000"), 51000);
  assert.equal(parseNum("46 681,06"), 46681.06);
  assert.equal(parseNum("0"), 0);
  assert.equal(parseNum(""), null);
  assert.equal(parseNum("abc"), null);
  assert.equal(parseNum("1,2,3"), null);
  assert.equal(parseNum("1e9"), null); // экспоненциальная запись — не формат оператора
  assert.equal(parseNum("2000000000"), null); // > 1e9 — переполнение
  assert.equal(numToInput(-12000.5), "-12000,5");
});

test("parseNum: типографский минус U+2212 и тире U+2013 читаются как минус (review 033, nit)", () => {
  // Плейсхолдер «…или −40 000» (dialogs.tsx) и тултипы печатают U+2212: скопированный
  // из них символ прежде давал «Введите число». Тире — тоже минус; диапазон «1–2»
  // числом не становится.
  assert.equal(parseNum("−40 000"), -40000);
  assert.equal(parseNum("–15,5"), -15.5);
  assert.equal(parseNum("−15"), -15);
  assert.equal(parseNum("– 15"), -15);
  assert.equal(parseNum("1–2"), null);
  assert.equal(parseNum("−"), null);
  assert.equal(numToInput(parseNum("−7")!), "-7");
});

test("putCorrectionDraft: замещает черновик того же ключа, соседи живы", () => {
  let d = EMPTY_DRAFTS;
  d = putCorrectionDraft(d, { direction: "Розница", group: "00005", month: M[1], value: 8500 });
  d = putCorrectionDraft(d, { direction: "Розница", group: "00005", month: M[1], value: 9000, basis: "согласовано" });
  d = putCorrectionDraft(d, { direction: "Розница", group: "00005", month: M[2], value: 100 });
  assert.equal(d.corrections.length, 2);
  assert.equal(d.corrections.find((c) => c.month === M[1])?.value, 9000);
  assert.equal(d.corrections.find((c) => c.month === M[1])?.basis, "согласовано");
  assert.ok(d.corrections.every((c) => c.id.length > 0));

  d = removeCorrectionDraft(d, "Розница", "00005", M[1]);
  assert.equal(d.corrections.length, 1);
  assert.equal(d.corrections[0].month, M[2]);
});

// ─── 036/П.3 (REQ-5): нулевые черновики гасятся ──────────────────────────────

test("036/П.3: корректировка «вернул как было» — черновика нет, счётчик не растёт", () => {
  // сохранённое значение клетки: Розница × 00005 × дек = 8500
  let d = EMPTY_DRAFTS;
  // ввод нового значения → черновик есть (счётчик растёт)
  d = putCorrectionDraft(d, { direction: "Розница", group: "00005", month: M[1], value: 9000 }, 8500);
  assert.equal(draftCount(d), 1);
  // вернул как было (8500 = сохранённому) → черновик гасится: ввод, равный
  // сохранённому, НЕ кладётся; прежний черновик ключа убран
  d = putCorrectionDraft(d, { direction: "Розница", group: "00005", month: M[1], value: 8500 }, 8500);
  assert.equal(draftCount(d), 0);
  assert.equal(d.corrections.length, 0);
  // ввод сразу = сохранённому (без черновика в сторе) — черновика нет
  d = putCorrectionDraft(d, { direction: "Розница", group: "00005", month: M[1], value: 8500, basis: "осн." }, 8500);
  assert.equal(draftCount(d), 0);
  // дробный float-шум: r2 сравнение — 8500.004 «равно» 8500
  d = putCorrectionDraft(d, { direction: "Розница", group: "00005", month: M[1], value: 8500.004 }, 8500);
  assert.equal(d.corrections.filter((c) => c.month === M[1]).length, 0);
  // соседний ключ без сохранённого значения — черновик кладётся (даже с тем же числом)
  d = putCorrectionDraft(d, { direction: "Розница", group: "00005", month: M[2], value: 8500 }, null);
  assert.equal(draftCount(d), 1);
  // сохранённого нет (null) — правка не «нулевая», черновик кладётся
  d = putCorrectionDraft(d, { direction: "Розница", group: "00005", month: M[0], value: 0 }, null);
  assert.equal(draftCount(d), 2);
});

test("036/П.3: перенос «вернул как было» — черновик гасится (масса = сохранённой пары)", () => {
  // сохранённый перенос 00002 · дек→янв = 40000
  const saved: ManualInputs = {
    corrections: [],
    transfers: [{ group: "00002", from: M[1], to: M[2], mass: 40000 }],
  };
  assert.equal(savedTransferMass(saved, "00002", M[1], M[2]), 40000);
  assert.equal(savedTransferMass(saved, "00002", M[0], M[1]), null);
  assert.equal(savedTransferMass(undefined, "00002", M[1], M[2]), null);

  let d = EMPTY_DRAFTS;
  d = putTransferDraft(d, { group: "00002", from: M[1], to: M[2], mass: 51000 }, 40000);
  assert.equal(draftCount(d), 1);
  // итог = сохранённому — гасится, счётчик не растёт
  d = putTransferDraft(d, { group: "00002", from: M[1], to: M[2], mass: 40000 }, 40000);
  assert.equal(draftCount(d), 0);
  // другой ключ — не нулевой
  d = putTransferDraft(d, { group: "00002", from: M[1], to: M[2], mass: 40000 }, 51000);
  assert.equal(draftCount(d), 1);
  // сохранённой пары нет — черновик кладётся
  d = putTransferDraft(d, { group: "00005", from: M[0], to: M[1], mass: 40000 }, null);
  assert.equal(draftCount(d), 2);
});

test("Q8: черновик переноса (знаковая масса) замещает исходящие из X, приходящие +M не трогает", () => {
  let d = EMPTY_DRAFTS;
  // исходящий черновик из X(дек) и приходящий в дек из ноя
  d = putTransferDraft(d, { group: "00002", from: M[1], to: M[2], mass: 40000 });
  d = putTransferDraft(d, { group: "00002", from: M[0], to: M[1], mass: 15000 });
  // другая группа — исходящий из того же X
  d = putTransferDraft(d, { group: "00005", from: M[1], to: M[2], mass: 5000 });
  assert.equal(d.transfers.length, 3);

  // новый итог X(дек)→X+1: замещает ТОЛЬКО исходящие из X группы 00002
  d = putTransferDraft(d, { group: "00002", from: M[1], to: M[2], mass: 51000, comp: "База 0 + запуск +51 000,00" });
  assert.equal(d.transfers.length, 3);
  const dec = d.transfers.filter((t) => t.group === "00002" && t.from === M[1]);
  assert.equal(dec.length, 1);
  assert.equal(dec[0].mass, 51000);
  assert.equal(dec[0].comp, "База 0 + запуск +51 000,00");
  // приходящий +M в дек — не тронут
  const inc = d.transfers.find((t) => t.group === "00002" && t.to === M[1] && t.from === M[0]);
  assert.ok(inc != null && inc.mass === 15000);
  // чужая группа — не тронута
  assert.ok(d.transfers.some((t) => t.group === "00005" && t.mass === 5000));

  // снятие исходящего из X маркером ●: клетка возвращается к сохранённому
  d = removeOutgoingTransferDraft(d, "00002", M[1]);
  assert.ok(!d.transfers.some((t) => t.group === "00002" && t.from === M[1]));
  assert.ok(d.transfers.some((t) => t.group === "00002" && t.from === M[0]));
});

// ─── 038/П.7 (Р.3, вариант Б): ввод 0 = убрать перенос — четыре исхода ────────

test("038/П.7 исход 1: черновик без сохранённого — ввод 0 снимает черновик, переноса нет", () => {
  let d = putTransferDraft(EMPTY_DRAFTS, {
    group: "00002",
    from: M[1],
    to: M[2],
    mass: 51000,
    comp: "База 0 + запуск +51 000,00",
  });
  // приходящий в X (из X−1) и чужая группа из того же X — соседи, не трогаются
  d = putTransferDraft(d, { group: "00002", from: M[0], to: M[1], mass: 15000 });
  d = putTransferDraft(d, { group: "00005", from: M[1], to: M[2], mass: 5000 });
  assert.equal(draftCount(d), 3);
  const r = applyTransferClear(d, undefined, "00002", M[1], M[2]);
  assert.equal(r.outcome, "cleared_draft");
  assert.equal(draftCount(r.drafts), 2); // черновиков минус один
  assert.ok(!r.drafts.transfers.some((t) => t.group === "00002" && t.from === M[1]));
  assert.ok(r.drafts.transfers.some((t) => t.group === "00002" && t.from === M[0] && t.mass === 15000));
  assert.ok(r.drafts.transfers.some((t) => t.group === "00005" && t.mass === 5000));
  // черновик mass 0 не появился, откат FR-031 не создан
  assert.ok(!r.drafts.transfers.some((t) => t.mass === 0));
  assert.equal(r.drafts.cancels.length, 0);
  // сохранённых нет и в пустом снимке — тот же исход
  const rEmpty = applyTransferClear(d, { corrections: [], transfers: [] }, "00002", M[1], M[2]);
  assert.equal(rEmpty.outcome, "cleared_draft");
  // сохранённый ДРУГОЙ пары — не «поверх»: тот же исход 1
  const savedOther: ManualInputs = {
    corrections: [],
    transfers: [{ group: "00002", from: M[0], to: M[1], mass: 40000 }],
  };
  assert.equal(applyTransferClear(d, savedOther, "00002", M[1], M[2]).outcome, "cleared_draft");
});

test("038/П.7 исход 2: черновик поверх сохранённого — ввод 0 снимает черновик, действует сохранённый", () => {
  const saved: ManualInputs = {
    corrections: [],
    transfers: [{ group: "00002", from: M[1], to: M[2], mass: 40000 }],
  };
  const d = putTransferDraft(EMPTY_DRAFTS, { group: "00002", from: M[1], to: M[2], mass: 51000 }, 40000);
  assert.equal(draftCount(d), 1);
  const r = applyTransferClear(d, saved, "00002", M[1], M[2]);
  assert.equal(r.outcome, "restored_saved");
  assert.equal(draftCount(r.drafts), 0); // черновиков минус один
  assert.equal(r.drafts.transfers.length, 0);
  // перенос вернулся к сохранённой записи — она снова действует в эффективном виде
  const eff = effectiveManual(saved, r.drafts);
  const t = eff.transfers.find((x) => x.group === "00002" && x.from === M[1]);
  assert.ok(t != null && t.mass === 40000 && t.isDraft !== true);
  // вариант Б: откат (cancels) не создаётся, сохранённый не помечен откатом
  assert.equal(r.drafts.cancels.length, 0);
  assert.equal(transferIsCancelled(r.drafts, "00002", M[1], M[2]), false);
});

test("038/П.7 исход 3: только сохранённый перенос — ввод 0 ничего не меняет, откат не создаётся", () => {
  const saved: ManualInputs = {
    corrections: [],
    transfers: [{ group: "00002", from: M[1], to: M[2], mass: 40000 }],
  };
  // соседняя корректировка — живёт, счётчик не меняется
  const d = putCorrectionDraft(EMPTY_DRAFTS, { direction: "Розница", group: "00005", month: M[1], value: 9000 });
  const r = applyTransferClear(d, saved, "00002", M[1], M[2]);
  assert.equal(r.outcome, "saved_only");
  assert.equal(r.drafts, d); // тот же объект: ничего не меняется
  assert.equal(draftCount(r.drafts), 1);
  assert.equal(r.drafts.transfers.length, 0); // строки mass 0 не появилось
  assert.equal(r.drafts.cancels.length, 0); // вариант Б: откат FR-031 не создаётся
  assert.equal(transferIsCancelled(r.drafts, "00002", M[1], M[2]), false);
});

test("038/П.7 исход 4: переноса не было — ввод 0 ничего не меняет", () => {
  const r = applyTransferClear(EMPTY_DRAFTS, undefined, "00002", M[1], M[2]);
  assert.equal(r.outcome, "nothing");
  assert.equal(r.drafts, EMPTY_DRAFTS);
  // в клетке X только приходящий черновик (из X−1) — это не перенос ИЗ X:
  // он живёт, его снимают в клетке X−1
  const d = putTransferDraft(EMPTY_DRAFTS, { group: "00002", from: M[0], to: M[1], mass: 15000 });
  const r2 = applyTransferClear(d, { corrections: [], transfers: [] }, "00002", M[1], M[2]);
  assert.equal(r2.outcome, "nothing");
  assert.equal(r2.drafts, d);
  assert.equal(draftCount(r2.drafts), 1);
});

test("FR-031: откат сохранённого переноса — отменяющая запись, идемпотентен", () => {
  let d = EMPTY_DRAFTS;
  d = cancelSavedTransfer(d, "00005", M[0], M[1], "Откат: согласовано ПДО");
  d = cancelSavedTransfer(d, "00005", M[0], M[1]); // повтор — не дублирует
  d = cancelSavedTransfer(d, "00005", M[1], M[2]);
  assert.equal(d.cancels.length, 2);
  assert.equal(transferIsCancelled(d, "00005", M[0], M[1]), true);
  assert.equal(transferIsCancelled(d, "00005", M[1], M[2]), true);
  assert.equal(transferIsCancelled(d, "00005", M[2], M[1]), false);
  // откат отката до «Сохранить»: сохранённый перенос возвращается
  d = removeCancelDraft(d, "00005", M[0], M[1]);
  assert.equal(transferIsCancelled(d, "00005", M[0], M[1]), false);
  assert.equal(d.cancels.length, 1);

  d = removeTransferDraft(d, "dt0"); // несуществующий id — no-op
  assert.equal(d.transfers.length, 0);
  // остался один откат-запись (M[1]→M[2]): корректировок и переносов нет
  assert.equal(draftCount(d), 1);
});

test("effectiveManual: черновик перекрывает сохранённое; откат и замещение гасят сохранённый перенос", () => {
  const saved: ManualInputs = {
    corrections: [
      { direction: "Клиенты Сетевики", group: "00002", month: M[1], value: -12000 },
    ],
    transfers: [
      { group: "00005", from: M[0], to: M[1], mass: 85000 },
      { group: "00002", from: M[1], to: M[2], mass: 40000 },
    ],
  };
  // черновик корректировки того же ключа — действующая; переносной черновик
  // замещает сохранённый полного ключа; откат гасит сохранённый 85 000
  const d = putTransferDraft(
    cancelSavedTransfer(EMPTY_DRAFTS, "00005", M[0], M[1]),
    { group: "00002", from: M[1], to: M[2], mass: 51000 },
  );
  const d2 = putCorrectionDraft(d, {
    direction: "Клиенты Сетевики",
    group: "00002",
    month: M[1],
    value: 15000,
  });
  const eff = effectiveManual(saved, d2);

  // корректировка: одна, черновик (действующая), помечен isDraft
  assert.equal(eff.corrections.length, 1);
  assert.equal(eff.corrections[0].value, 15000);
  assert.equal(eff.corrections[0].isDraft, true);

  // переносы: 85 000 (откат) исчез; 40 000 замещён итогом 51 000
  assert.equal(eff.transfers.length, 1);
  assert.equal(eff.transfers[0].group, "00002");
  assert.equal(eff.transfers[0].mass, 51000);
  assert.equal(eff.transfers[0].isDraft, true);
  // пустые черновики — сохранённые как есть
  const eff0 = effectiveManual(saved, EMPTY_DRAFTS);
  assert.equal(eff0.transfers.length, 2);
  assert.equal(eff0.corrections.length, 1);
});

test("draftCount: считает и откат-записи; основание черновика опционально (030/П.4)", () => {
  let d = EMPTY_DRAFTS;
  d = putCorrectionDraft(d, { direction: "Розница", group: "00005", month: M[1], value: 8500, basis: "  ок (Ткачук)  " });
  d = putTransferDraft(d, { group: "00005", from: M[0], to: M[1], mass: 5000, basis: "12" });
  d = cancelSavedTransfer(d, "00002", M[0], M[1]);
  assert.equal(draftCount(d), 3);
  // основание может быть пустым/коротким — блок unnamed снят (REQ-4)
  assert.equal(d.transfers[0].basis, "12");
});

test("attachAuditBasis: основание действующей строки — первая (свежая) запись ключа", () => {
  const saved: ManualInputs = {
    corrections: [
      { direction: "Клиенты Сетевики", group: "00002", month: M[1], value: -12000 },
    ],
    transfers: [{ group: "00005", from: M[0], to: M[1], mass: 85000 }],
  };
  // свежими первыми: вторая запись ключа (старая) — не основание действующей
  const audit = [
    { period: M[1], request_period: M[1], direction_code: "Сети", analytic_group_code: "00002", external_ref: "новая правка" },
    { period: M[1], request_period: M[1], direction_code: "Сети", analytic_group_code: "00002", external_ref: "старая правка" },
    { period: M[1], request_period: M[0], direction_code: "Итого", analytic_group_code: "00005", external_ref: "недовыпуск цеха" },
  ];
  const eff = attachAuditBasis(saved, audit, { "Сети": "Клиенты Сетевики" });
  assert.equal(eff.corrections[0].basis, "новая правка");
  assert.equal(eff.transfers[0].basis, "недовыпуск цеха");
  // без аудита — оснований нет (строки тултипа стр. 2 не выводятся)
  const eff0 = attachAuditBasis(saved, [], { "Сети": "Клиенты Сетевики" });
  assert.equal(eff0.corrections[0].basis, undefined);
});

test("ключи стора стабильны (corrKey/trfKey)", () => {
  assert.equal(corrKey("a", "b", "c"), "a|b|c");
  assert.equal(trfKey("g", "f", "t"), "g|f|t");
});

test("030/П.3: putReorderPair — пара X: +|Ez| / X+1: −|Ez| поверх действующих (замещение)", () => {
  // Действующие корректировки строки: сохранённая X(дек) = 100, черновик X+1(янв) = 50.
  // Пара с дефицитом 200: X = 100 + 200 = 300 (замещает сохранённую), X+1 = 50 − 200 = −150
  // (замещает черновик). Оба — ОБЫЧНЫЕ черновики корректировок, минус допустим (П.2).
  let d = putCorrectionDraft(EMPTY_DRAFTS, {
    direction: "Розница",
    group: "00001",
    month: M[2],
    value: 50,
  });
  d = putReorderPair(d, {
    direction: "Розница",
    group: "00001",
    monthX: M[1],
    monthX1: M[2],
    deficit: 200,
    kmX: 100,
    kmX1: 50,
  });
  assert.equal(d.corrections.length, 2);
  assert.equal(d.corrections.find((c) => c.month === M[1])?.value, 300);
  assert.equal(d.corrections.find((c) => c.month === M[2])?.value, -150);
  // повторная пара на том же дефиците — идемпотентна по значениям (замещение ключей)
  d = putReorderPair(d, {
    direction: "Розница",
    group: "00001",
    monthX: M[1],
    monthX1: M[2],
    deficit: 200,
    kmX: 300,
    kmX1: -150,
  });
  assert.equal(d.corrections.length, 2);
  assert.equal(d.corrections.find((c) => c.month === M[1])?.value, 500);
  assert.equal(d.corrections.find((c) => c.month === M[2])?.value, -350);
});

test("030/П.3: после пары ЕщеЗаяв(X) = 0, ЕщеЗаяв(X+1) уменьшен на N (computeAll)", () => {
  // Строка: ПП = 1000, ЗУ = 1300 → ЕщеЗаяв = −300 + км (перезаказ). Действующие:
  // сохранённая корректировка X(дек) = 100 → Ez(X) = −200; черновик X+1(янв) = 50 →
  // Ez(X+1) = −250. Пара (+200 / −200): Ez(X) = 0, Ez(X+1) = −450 (−250 − 200).
  const months = [...M];
  const rows: OrdersRowInput[] = [
    {
      direction: "Розница",
      group: "00001",
      nesogl: null,
      months: Object.fromEntries(
        months.map((m) => [m, { planPrev: 1000, zayaUtv: 1300, zayaUtvD: null, ost: null }]),
      ),
    },
  ];
  const screen: ScreenInput = { months, rows, groups: [] };
  const saved: ManualInputs = {
    corrections: [{ direction: "Розница", group: "00001", month: M[1], value: 100 }],
    transfers: [],
  };
  const locks = [true, true, true]; // все открыты — X+1 (янв) доступен
  const withDraft = putCorrectionDraft(EMPTY_DRAFTS, {
    direction: "Розница",
    group: "00001",
    month: M[2],
    value: 50,
  });
  const before = computeAll(screen, effectiveManual(saved, withDraft), locks);
  const rcBefore = before.rowCalc.get("Розница|00001")!;
  assert.ok(Math.abs(rcBefore[1].ez - -200) < 0.01);
  assert.ok(Math.abs(rcBefore[2].ez - -250) < 0.01);

  const d = putReorderPair(withDraft, {
    direction: "Розница",
    group: "00001",
    monthX: M[1],
    monthX1: M[2],
    deficit: Math.abs(rcBefore[1].ez),
    kmX: 100,
    kmX1: 50,
  });
  const after = computeAll(screen, effectiveManual(saved, d), locks);
  const rcAfter = after.rowCalc.get("Розница|00001")!;
  assert.ok(Math.abs(rcAfter[1].ez - 0) < 0.01, `Ez(X): ${rcAfter[1].ez}`);
  assert.ok(Math.abs(rcAfter[2].ez - -450) < 0.01, `Ez(X+1): ${rcAfter[2].ez}`);
  // ПланНовый = ЗУ + ЕщеЗаяв следует за ЕщеЗаяв
  assert.ok(Math.abs(rcAfter[1].pn - 1300) < 0.01);
  assert.ok(Math.abs(rcAfter[2].pn - 850) < 0.01);
});


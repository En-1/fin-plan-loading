// Тесты П.4 «Запись входов» (REQ-5): сборка пачки DeclaredRowIn (периоды Р-8,
// знаки конвенции, развязка дубля полного ключа, client_ref, основания шага 2),
// маппинг ответов POST 200/409/422 на состояния экрана, погашение черновиков.
// node:test — чистая логика без DOM/API (паттерн drafts.test.ts).

import assert from "node:assert/strict";
import test from "node:test";

import type { ReleasePlanSnapshot } from "../api.ts";
import { vitrineDirectionCode } from "./model.ts";
import type { ManualInputs } from "./formulas.ts";
import {
  applyTransferClear,
  cancelSavedTransfer,
  effectiveManual,
  putCorrectionDraft,
  putTransferDraft,
  trfKey,
  EMPTY_DRAFTS,
  type Drafts,
} from "./drafts.ts";
import {
  applyFreshOperands,
  buildDeclaredBatch,
  buildPlanVersionPayload,
  deterministicClientRef,
  fmtMassG,
  mapSaveOutcome,
  modeOfVersion,
  parentForNewVersion,
  ruPlural,
  TRANSFER_DIRECTION_CODE,
  versionBanner,
  versionScopeParams,
  VERSION_COMMENT,
} from "./saveflow.ts";

const M = ["2026-11-01", "2026-12-01", "2027-01-01"] as const;

function snap(overrides?: Partial<ReleasePlanSnapshot>): ReleasePlanSnapshot {
  return {
    snapshot: { capture_id: 412, as_of: "2026-11-17T09:40:00", row_count: 10, grain: "summary" },
    window: [...M],
    basis: {
      selected: {
        load_batch_id: 103,
        loaded_at: "2026-11-17T10:00:00",
        param_year: 2027,
        param_plan_kind: "Оперативный",
        as_of: "2026-11-17",
        source_file: "operational-103.xlsx",
        capture_id: 412,
      },
      versions: [],
      versions_under: [],
    },
    captures: [],
    annual_batches: [],
    directions: [],
    groups: [],
    facts: [],
    declared_current: [],
    transfers: [],
    unsaved_formations: [],
    basis_plan: [],
    annual_plan: [],
    ...overrides,
  };
}

function build(drafts: Drafts, extra?: {
  snapshot?: ReleasePlanSnapshot;
  savedManual?: ManualInputs;
  basisById?: Record<string, string>;
  clientRef?: string;
  parentBatchId?: number;
  refNonce?: number;
}) {
  const s = extra?.snapshot ?? snap();
  return buildDeclaredBatch({
    drafts,
    snapshot: s,
    savedManual: extra?.savedManual ?? { corrections: [], transfers: [] },
    directionCodeOf: vitrineDirectionCode,
    basisById: extra?.basisById ?? {},
    clientRef: extra?.clientRef === undefined ? "ref-1" : extra.clientRef,
    // 034/П.2: родитель (27) ≠ эталон (103) — развод понятий виден в тестах.
    parentBatchId: extra?.parentBatchId ?? 27,
    refNonce: extra?.refNonce,
  });
}

function draftCorr(d: Drafts, direction: string, group: string, month: string, value: number, basis?: string): Drafts {
  return putCorrectionDraft(d, { direction, group, month, value, basis });
}

function draftTrf(d: Drafts, group: string, from: string, to: string, mass: number, basis?: string, comp?: string): Drafts {
  return putTransferDraft(d, { group, from, to, mass, basis, comp, base: 0, delta: mass });
}

// ─── client_ref и масса ─────────────────────────────────────────────────────

// ─── 034/П.6 (REQ-6): детерминированный client_ref ──────────────────────────

test("034/П.6: те же составляющие — ТОТ ЖЕ ключ (повтор «Сохранить» без изменений)", () => {
  const rows = [
    {
      period: "2026-12-01",
      request_period: "2026-12-01",
      direction_code: "Розница",
      analytic_group_code: "00005",
      mass_g: "8500.000",
      capture_id: 412,
      load_batch_id: 27,
      origin: "manual",
      external_ref: "осн",
    },
  ];
  const a = deterministicClientRef({ basisBatchId: 103, captureId: 412, parentBatchId: 27, rows, comment: VERSION_COMMENT });
  const b = deterministicClientRef({ basisBatchId: 103, captureId: 412, parentBatchId: 27, rows, comment: VERSION_COMMENT });
  assert.equal(a, b, "идемпотентный повтор — тот же ключ, сервер вернёт 200 существующей");
  assert.match(a, /^scr-[0-9a-f]{32}$/);
});

test("034/П.6: смена любой составляющей — НОВЫЙ ключ (эталон/слепок/родитель/строки/комментарий)", () => {
  const mk = (over: { basis?: number; cap?: number; parent?: number | null; mass?: string; comment?: string }) =>
    deterministicClientRef({
      basisBatchId: over.basis ?? 103,
      captureId: over.cap ?? 412,
      parentBatchId: over.parent === undefined ? 27 : over.parent,
      comment: over.comment ?? VERSION_COMMENT,
      rows: [
        {
          period: "2026-12-01",
          request_period: "2026-12-01",
          direction_code: "Розница",
          analytic_group_code: "00005",
          mass_g: over.mass ?? "8500.000",
          capture_id: 412,
          load_batch_id: 27,
          origin: "manual",
          external_ref: "осн",
        },
      ],
    });
  const base = mk({});
  assert.notEqual(mk({ basis: 104 }), base, "другой эталон — новая запись");
  assert.notEqual(mk({ cap: 413 }), base, "другой слепок — новая запись");
  assert.notEqual(mk({ parent: 28 }), base, "stale-переключение родителя — новая запись (цикл 409)");
  assert.notEqual(mk({ parent: null }), base, "родитель NULL — другая запись");
  assert.notEqual(mk({ mass: "8500.001" }), base, "другая масса строки — новая запись");
  assert.notEqual(mk({ comment: "другой" }), base, "другой комментарий — новая запись");
});

test("034/П.6: порядок строк пачки ключ НЕ меняет (сортировка по полному ключу)", () => {
  const row = (period: string, group: string) => ({
    period,
    request_period: period,
    direction_code: "Розница",
    analytic_group_code: group,
    mass_g: "1.000",
    capture_id: 412,
    load_batch_id: 27,
    origin: "manual",
    external_ref: "",
  });
  const a = deterministicClientRef({
    basisBatchId: 103,
    captureId: 412,
    parentBatchId: 27,
    rows: [row("2026-11-01", "00002"), row("2026-12-01", "00005")],
    comment: VERSION_COMMENT,
  });
  const b = deterministicClientRef({
    basisBatchId: 103,
    captureId: 412,
    parentBatchId: 27,
    rows: [row("2026-12-01", "00005"), row("2026-11-01", "00002")],
    comment: VERSION_COMMENT,
  });
  assert.equal(a, b, "сборка в другом порядке — тот же ключ");
});

test("034/П.6: buildDeclaredBatch с clientRef=null несёт детерминированный ключ пачки", () => {
  const d = draftCorr(EMPTY_DRAFTS, "Розница", "00005", M[2], 8500, "осн");
  const a = build(d, { clientRef: null });
  const b = build(d, { clientRef: null });
  assert.ok(a.ok && b.ok);
  if (!a.ok || !b.ok) return;
  assert.equal(a.payload.client_ref, b.payload.client_ref, "повтор сборки — тот же ключ");
  assert.match(a.payload.client_ref, /^scr-[0-9a-f]{32}$/);
  // смена родителя (stale-переключение) — новый ключ при том же теле черновиков
  const c = build(d, { clientRef: null, parentBatchId: 28 });
  assert.ok(c.ok);
  if (!c.ok) return;
  assert.notEqual(c.payload.client_ref, a.payload.client_ref);
});

test("034/П.6: refNonce — конфликт-разворот: та же пачка, НОВЫЙ ключ", () => {
  const d = draftCorr(EMPTY_DRAFTS, "Розница", "00005", M[2], 8500, "осн");
  const a = build(d, { clientRef: null });
  const b = build(d, { clientRef: null, refNonce: 1 });
  assert.ok(a.ok && b.ok);
  if (!a.ok || !b.ok) return;
  assert.notEqual(a.payload.client_ref, b.payload.client_ref, "«Начать новую пачку» — новый client_ref");
  assert.ok(b.payload.client_ref.endsWith("-n1"), "nonce суффиксуется");
});

test("fmtMassG: три знака всегда, знак честно", () => {
  assert.equal(fmtMassG(8500), "8500.000");
  assert.equal(fmtMassG(46681.06), "46681.060");
  assert.equal(fmtMassG(0), "0.000");
  assert.equal(fmtMassG(-12000), "-12000.000");
});

// ─── Конвенции периодов и знаков ────────────────────────────────────────────

test("корректировка = строка с РАВНЫМИ периодами; операнды и client_ref из пачки", () => {
  const d = draftCorr(EMPTY_DRAFTS, "Розница", "00005", M[2], 8500, "Дозаявка по акции, Ткачук 17.11");
  const r = build(d, { clientRef: "ui-42" });
  assert.ok(r.ok);
  if (!r.ok) return;
  assert.equal(r.payload.client_ref, "ui-42");
  assert.equal(r.payload.rows.length, 1);
  const row = r.payload.rows[0];
  assert.equal(row.period, M[2]);
  assert.equal(row.request_period, M[2]);
  assert.equal(row.direction_code, "Розница"); // канон vitrineDirectionCode
  assert.equal(row.analytic_group_code, "00005");
  assert.equal(row.mass_g, "8500.000");
  assert.equal(row.origin, "manual");
  assert.equal(row.capture_id, 412);
  assert.equal(row.load_batch_id, 27, "034/П.2: строки Р-3 несут РОДИТЕЛЯ (27), не эталон (103)");
  assert.equal(row.external_ref, "Дозаявка по акции, Ткачук 17.11");
  // предпросмотр: «было→станет»
  assert.equal(r.rows[0].oldMass, null);
  assert.equal(r.rows[0].newMass, 8500);
});

test("перенос = пара периодов Р-8 (request_period=X, period=X+1), знаковая масса, состав в комментарии", () => {
  const d = draftTrf(
    EMPTY_DRAFTS,
    "00005",
    M[1],
    M[2],
    51000,
    "Недовыпуск цеха, ПДО 14.11",
    "База 46 681,06 + запуск +5 000,00",
  );
  const r = build(d);
  assert.ok(r.ok);
  if (!r.ok) return;
  const row = r.payload.rows[0];
  assert.equal(row.request_period, M[1]); // X — исходящий (минус в клетке X)
  assert.equal(row.period, M[2]); // X+1 — приходящий (плюс)
  assert.equal(row.mass_g, "51000.000"); // положительный перенос — как есть (знаковая масса)
  assert.equal(row.direction_code, TRANSFER_DIRECTION_CODE); // «Итого» — групповая правка
  assert.equal(row.external_ref, "Недовыпуск цеха, ПДО 14.11 · База 46 681,06 + запуск +5 000,00");
  // предпросмотр: клетка конвенции не вpayload — знаки показывает модаль (−X/+X+1)
  assert.equal(r.rows[0].oldMass, null);
  assert.equal(r.rows[0].newMass, 51000);
});

test("033/П.6: минус-перенос — знаковая масса в payload, сборка не блокирует", () => {
  const d = draftTrf(EMPTY_DRAFTS, "00005", M[1], M[2], -12000, "Возврат плана в X, ПДО 18.12");
  const r = build(d);
  assert.ok(r.ok);
  if (!r.ok) return;
  const row = r.payload.rows[0];
  assert.equal(row.request_period, M[1]); // X — исходящий; минус разворачивает клетки
  assert.equal(row.period, M[2]);
  assert.equal(row.mass_g, "-12000.000"); // ЗНАК: минус = обратный перенос X+1 → X
  assert.equal(row.direction_code, TRANSFER_DIRECTION_CODE);
  assert.equal(r.rows[0].newMass, -12000);
});

test("перенос поверх сохранённого: тот же полный ключ (код направления от сохранённого), «было» из снимка", () => {
  const s = snap({
    transfers: [
      {
        batch_id: 602,
        direction_code: "Сети",
        analytic_group_code: "00002",
        period: M[2],
        request_period: M[1],
        mass_g: "40000.000",
      },
    ],
  });
  const saved: ManualInputs = {
    corrections: [],
    transfers: [{ group: "00002", from: M[1], to: M[2], mass: 40000 }],
  };
  const d = draftTrf(EMPTY_DRAFTS, "00002", M[1], M[2], 51000, "правка переноса");
  const r = build(d, { snapshot: s, savedManual: saved });
  assert.ok(r.ok);
  if (!r.ok) return;
  const row = r.payload.rows[0];
  assert.equal(row.direction_code, "Сети"); // НЕ «Итого»: правит ключ сохранённого
  assert.equal(row.mass_g, "51000.000");
  assert.equal(r.rows[0].oldMass, 40000); // предпросмотр: 40 000 → 51 000
});

test("откат сохранённого переноса (FR-031): масса 0 той же пары периодов и того же кода", () => {
  const s = snap({
    transfers: [
      {
        batch_id: 602,
        direction_code: "Сети",
        analytic_group_code: "00002",
        period: M[2],
        request_period: M[1],
        mass_g: "40000.000",
      },
    ],
  });
  const saved: ManualInputs = {
    corrections: [],
    transfers: [{ group: "00002", from: M[1], to: M[2], mass: 40000 }],
  };
  let d = cancelSavedTransfer(EMPTY_DRAFTS, "00002", M[1], M[2], "согласование отменено");
  d = draftCorr(d, "Розница", "00005", M[2], 100, "осн"); // соседняя строка — не мешает
  const r = build(d, { snapshot: s, savedManual: saved });
  assert.ok(r.ok);
  if (!r.ok) return;
  const cancel = r.payload.rows.find((x) => x.mass_g === "0.000");
  assert.ok(cancel != null);
  assert.equal(cancel?.period, M[2]);
  assert.equal(cancel?.request_period, M[1]);
  assert.equal(cancel?.direction_code, "Сети");
  assert.equal(cancel?.analytic_group_code, "00002");
  assert.equal(cancel?.external_ref, "согласование отменено");
  const info = r.rows.find((x) => x.kind === "cancel");
  assert.equal(info?.oldMass, 40000);
  assert.equal(info?.newMass, 0);
});

test("038/П.7: 0 строкой переноса не уходит — mass 0 в черновиках отклоняется сборкой; после applyTransferClear их нет", () => {
  const s = snap({
    transfers: [
      {
        batch_id: 602,
        direction_code: "Сети",
        analytic_group_code: "00002",
        period: M[2],
        request_period: M[1],
        mass_g: "40000.000",
      },
    ],
  });
  const saved: ManualInputs = {
    corrections: [],
    transfers: [{ group: "00002", from: M[1], to: M[2], mass: 40000 }],
  };
  // страховка: mass 0 всё же попал в transfers (напр., через putTransferDraft
  // напрямую, минуя правило П.7) — пачка не собирается, сервер 0 не получит
  const zero = draftTrf(EMPTY_DRAFTS, "00002", M[1], M[2], 0);
  assert.equal(zero.transfers.length, 1);
  const rz = build(zero, { snapshot: s, savedManual: saved });
  assert.ok(!rz.ok);
  if (!rz.ok) assert.match(rz.error, /масса 0 запрещена/);
  // правило П.7 (вариант Б): ввод 0 поверх черновика — черновик снят, в пачке
  // нет ни строки mass 0, ни строки переноса, ни отменяющей записи
  let d = draftTrf(EMPTY_DRAFTS, "00002", M[1], M[2], 51000, "правка переноса");
  d = draftCorr(d, "Розница", "00005", M[2], 100, "осн");
  const cleared = applyTransferClear(d, saved, "00002", M[1], M[2]);
  assert.equal(cleared.outcome, "restored_saved");
  assert.ok(!cleared.drafts.transfers.some((t) => t.mass === 0));
  assert.equal(cleared.drafts.cancels.length, 0);
  const out = build(cleared.drafts, { snapshot: s, savedManual: saved });
  assert.ok(out.ok);
  if (!out.ok) return;
  assert.ok(!out.payload.rows.some((x) => x.mass_g === "0.000"));
  assert.ok(!out.rows.some((x) => x.kind === "trf" || x.kind === "cancel"));
  assert.equal(out.payload.rows.length, 1); // осталась только соседняя корректировка
  assert.equal(out.rows[0].kind, "corr");
});

test("дубль полного ключа развязан: откат + черновик того же ключа → ОДНА строка (черновик)", () => {
  const s = snap({
    transfers: [
      {
        batch_id: 602,
        direction_code: "Сети",
        analytic_group_code: "00002",
        period: M[2],
        request_period: M[1],
        mass_g: "40000.000",
      },
    ],
  });
  const saved: ManualInputs = {
    corrections: [],
    transfers: [{ group: "00002", from: M[1], to: M[2], mass: 40000 }],
  };
  // оператор сначала пометил откат сохранённого, затем ввёл новый итог того же ключа
  let d = cancelSavedTransfer(EMPTY_DRAFTS, "00002", M[1], M[2], "отменяю");
  d = draftTrf(d, "00002", M[1], M[2], 51000, "новый итог");
  const r = build(d, { snapshot: s, savedManual: saved });
  assert.ok(r.ok);
  if (!r.ok) return;
  assert.equal(r.payload.rows.length, 1); // парсер 019 дубль бы отверг — здесь его нет
  assert.equal(r.payload.rows[0].mass_g, "51000.000"); // черновик замещает отменяющую запись
  assert.equal(r.payload.rows[0].direction_code, "Сети");
  assert.equal(r.rows[0].kind, "trf");
  assert.equal(r.rows[0].oldMass, 40000); // было (сохранённое) → станет 51 000
  // ключи пачки уникальны — страховка от 422 «дубль полного ключа»
  const keys = r.payload.rows.map((x) => [x.period, x.request_period, x.direction_code, x.analytic_group_code].join("|"));
  assert.equal(new Set(keys).size, keys.length);
});

test("дубли ключей отсутствуют и на смеси: корректировки + откаты + переносы", () => {
  const s = snap({
    transfers: [
      {
        batch_id: 602,
        direction_code: "Сети",
        analytic_group_code: "00002",
        period: M[2],
        request_period: M[1],
        mass_g: "40000.000",
      },
      {
        batch_id: 603,
        direction_code: "Итого",
        analytic_group_code: "00005",
        period: M[1],
        request_period: M[0],
        mass_g: "85000.000",
      },
    ],
  });
  const saved: ManualInputs = {
    corrections: [],
    transfers: [
      { group: "00002", from: M[1], to: M[2], mass: 40000 },
      { group: "00005", from: M[0], to: M[1], mass: 85000 },
    ],
  };
  let d = EMPTY_DRAFTS;
  d = draftCorr(d, "Розница", "00005", M[2], 8500, "осн 1");
  d = draftCorr(d, "Клиенты Сетевики", "00002", M[2], -12000, "осн 2");
  d = draftTrf(d, "00005", M[0], M[1], 15000, "осн 3"); // пара ноя→дек — тот же ключ, что откат ниже
  d = cancelSavedTransfer(d, "00002", M[1], M[2], "осн 4"); // откат «Сети 40000»
  d = cancelSavedTransfer(d, "00005", M[0], M[1], "осн 5"); // откат «Итого 85000» — замещается черновиком
  const r = build(d, { snapshot: s, savedManual: saved });
  assert.ok(r.ok);
  if (!r.ok) return;
  // 2 корректировки + откат 00002 + перенос 00005 (откат 00005 замещён — дубля ключа нет)
  assert.equal(r.payload.rows.length, 4);
  const trf = r.rows.find((x) => x.kind === "trf");
  assert.equal(trf?.oldMass, 85000); // «было» — сохранённое значение того же ключа
  assert.equal(trf?.newMass, 15000);
  const keys = r.payload.rows.map((x) => [x.period, x.request_period, x.direction_code, x.analytic_group_code].join("|"));
  assert.equal(new Set(keys).size, keys.length);
});

// ─── Основания шага 2 (030/П.4: опционально) ─────────────────────────────────

test("основание опционально (REQ-4): черновик без основания — пачка собирается, external_ref «»", () => {
  let d = draftCorr(EMPTY_DRAFTS, "Розница", "00005", M[2], 100); // без основания
  d = draftTrf(d, "00002", M[1], M[2], 40000); // без основания
  const r = build(d);
  assert.ok(r.ok); // блок unnamed снят — «Сохранить» проходит
  if (r.ok) {
    for (const row of r.payload.rows) assert.equal(row.external_ref, "");
    assert.equal(r.rows.every((x) => !x.basis), true);
  }
});

test("основание из шага 2 (basisById) попадает в пачку, draft.basis сильнее", () => {
  let d = draftCorr(EMPTY_DRAFTS, "Розница", "00005", M[2], 100); // без основания
  d = draftTrf(d, "00002", M[1], M[2], 40000, "в форме");
  const idCorr = d.corrections[0].id;
  const filled = build(d, { basisById: { [idCorr]: "  коротко " } });
  assert.ok(filled.ok);
  if (filled.ok) {
    const corr = filled.rows.find((x) => x.draftId === idCorr);
    assert.equal(corr?.basis, "коротко"); // trim
    assert.equal(filled.payload.rows.find((x) => x.analytic_group_code === "00005")?.external_ref, "коротко");
  }
  // draft.basis сильнее basisById
  const overridden = build(d, { basisById: { [d.transfers[0].id]: "из шага 2" } });
  assert.ok(overridden.ok);
  if (overridden.ok) {
    const trf = overridden.rows.find((x) => x.kind === "trf");
    assert.equal(trf?.basis, "в форме");
    assert.equal(overridden.payload.rows.find((x) => x.analytic_group_code === "00002")?.external_ref, "в форме");
  }
});

test("блокировки сборки: без базиса / без слепка / направление без кода / перенос 0 / пустая пачка", () => {
  const noBasis = snap({ basis: { selected: null, versions: [] } });
  const resNoBasis = build(draftCorr(EMPTY_DRAFTS, "Розница", "00005", M[2], 1, "осн"), { snapshot: noBasis });
  assert.equal(resNoBasis.ok, false);
  // В12/П.4 (026): человекочитаемое сообщение — что делать, а не технический текст
  if (!resNoBasis.ok) assert.match(resNoBasis.error, /Базис не создан: скачайте шаблон с меткой/);

  const noCap = snap({ snapshot: null });
  assert.equal(build(draftCorr(EMPTY_DRAFTS, "Розница", "00005", M[2], 1, "осн"), { snapshot: noCap }).ok, false);

  // направление вне канона vitrineDirectionCode (факт с незнакомым именем)
  const unknown = build(draftCorr(EMPTY_DRAFTS, "Неизвестное направление", "00005", M[2], 1, "осн"));
  assert.equal(unknown.ok, false);
  if (!unknown.ok) assert.match(unknown.error, /без кода справочника/);

  // перенос с нулевой массой (страховка 033/П.6: 0 запрещён — пустого итога не бывает)
  const trfZero = build(draftTrf(EMPTY_DRAFTS, "00002", M[1], M[2], 0, "осн"));
  assert.equal(trfZero.ok, false);

  // откат без сохранённого переноса в снимке — полный ключ не собирается
  const orphanCancel = build(cancelSavedTransfer(EMPTY_DRAFTS, "00002", M[1], M[2], "осн"));
  assert.equal(orphanCancel.ok, false);

  assert.equal(build(EMPTY_DRAFTS).ok, false); // пустая пачка
});

// ─── Маппинг ответов POST на состояния экрана ───────────────────────────────

test("200 created: flow saved, баннер с числом строк, черновики погашены, снимок перечитан", () => {
  const p = mapSaveOutcome({
    kind: "accepted",
    accepted: { batch_id: 615, created: true, row_count: 3, loaded_at: "2026-11-25T16:00:00" },
  });
  assert.equal(p.flow, "saved");
  assert.match(p.banner ?? "", /Входы записаны: 3 строки, пачка #615/);
  assert.equal(p.clearDrafts, true);
  assert.equal(p.reloadSnapshot, true);
  assert.equal(p.modalError, null);
});

test("200 идемпотентный повтор (created=false): «уже записаны» — НЕ ошибка, погашение то же", () => {
  const p = mapSaveOutcome({
    kind: "accepted",
    accepted: { batch_id: 615, created: false, row_count: 21, loaded_at: "2026-11-25T16:00:00" },
  });
  assert.equal(p.flow, "saved");
  assert.match(p.banner ?? "", /уже записаны: 21 строка.*дубля нет/);
  assert.equal(p.clearDrafts, true);
  assert.equal(p.reloadSnapshot, true);
});

test("409 stale_basis: flow stale, черновики живы, снимок НЕ перечитывается молча", () => {
  const p = mapSaveOutcome({ kind: "stale", message: "слепок capture_id=412 устарел: есть свежий capture_id=413" });
  assert.equal(p.flow, "stale");
  assert.match(p.banner ?? "", /capture_id=413/);
  assert.equal(p.clearDrafts, false);
  assert.equal(p.reloadSnapshot, false);
});

test("409 client_ref_conflict: flow conflict, черновики живы", () => {
  const p = mapSaveOutcome({ kind: "conflict", message: "тот же ключ отправки с другим телом" });
  assert.equal(p.flow, "conflict");
  assert.match(p.banner ?? "", /Конфликт записи/);
  assert.equal(p.clearDrafts, false);
});

test("422: flow idle, {detail} — в модаль, черновики живы (правка не вышла)", () => {
  const p = mapSaveOutcome({ kind: "rejected", message: "rows[1].mass_g: масса неотрицательна, получено -12000" });
  assert.equal(p.flow, "idle");
  assert.equal(p.banner, null);
  assert.equal(p.modalError, "rows[1].mass_g: масса неотрицательна, получено -12000");
  assert.equal(p.clearDrafts, false);
  assert.equal(p.reloadSnapshot, false);
});

// ─── Погашение черновиков после успеха ──────────────────────────────────────

test("погашение: после успеха сток очищен — витрина равна сохранённым входам", () => {
  const saved: ManualInputs = {
    corrections: [{ direction: "Розница", group: "00005", month: M[2], value: 8500, basis: "осн" }],
    transfers: [{ group: "00002", from: M[1], to: M[2], mass: 40000, basis: "осн" }],
  };
  let d = draftCorr(EMPTY_DRAFTS, "Сети", "00002", M[2], -12000, "осн");
  d = draftTrf(d, "00005", M[0], M[1], 15000, "осн");
  // до записи: черновики поверх сохранённых
  const eff = effectiveManual(saved, d);
  assert.equal(eff.corrections.length, 2);
  assert.equal(eff.transfers.length, 2);
  assert.ok(eff.corrections.some((c) => c.isDraft));
  // успех → clearDrafts: страница кладёт EMPTY_DRAFTS
  const effAfter = effectiveManual(saved, EMPTY_DRAFTS);
  assert.equal(effAfter.corrections.length, 1);
  assert.equal(effAfter.transfers.length, 1);
  assert.ok(effAfter.corrections.every((c) => !c.isDraft));
  assert.equal(trfKey(effAfter.transfers[0].group, effAfter.transfers[0].from, effAfter.transfers[0].to), trfKey("00002", M[1], M[2]));
});

// ─── Плюрализация баннера ───────────────────────────────────────────────────

test("ruPlural: 1 строка / 2 строки / 5 строк / 11 строк / 21 строка", () => {
  const f = (n: number): string => `${n} ${ruPlural(n, "строка", "строки", "строк")}`;
  assert.equal(f(1), "1 строка");
  assert.equal(f(2), "2 строки");
  assert.equal(f(5), "5 строк");
  assert.equal(f(11), "11 строк");
  assert.equal(f(21), "21 строка");
});

// ─── П.6 (окна 027): откаты несут reverts_batch_id ──────────────────────────

test("откат несёт reverts_batch_id: батч отменяемой записи в payload пачки", () => {
  const s = snap({
    transfers: [
      {
        batch_id: 602,
        direction_code: "Сети",
        analytic_group_code: "00002",
        period: M[2],
        request_period: M[1],
        mass_g: "40000.000",
      },
    ],
  });
  const d = cancelSavedTransfer(EMPTY_DRAFTS, "00002", M[1], M[2], "согласование отменено");
  const r = build(d, { snapshot: s });
  assert.ok(r.ok);
  if (!r.ok) return;
  assert.equal(r.payload.reverts_batch_id, 602); // батч сохранённого переноса
  assert.equal(r.payload.rows[0].mass_g, "0.000"); // сама отмена — 0-масса того же ключа
});

test("разнобатчевые откаты и откаты без: reverts_batch_id не ставится (поле одно на пачку)", () => {
  // Откатов нет — поле не ставится вовсе.
  const noCancel = build(draftCorr(EMPTY_DRAFTS, "Розница", "00005", M[2], 100, "осн"));
  assert.ok(noCancel.ok);
  if (noCancel.ok) assert.equal(noCancel.payload.reverts_batch_id, undefined);

  // Два отката записей РАЗНЫХ батчей: одно поле не выражает оба — остаёмся на 0-массе.
  const s = snap({
    transfers: [
      {
        batch_id: 602,
        direction_code: "Сети",
        analytic_group_code: "00002",
        period: M[2],
        request_period: M[1],
        mass_g: "40000.000",
      },
      {
        batch_id: 603,
        direction_code: "Итого",
        analytic_group_code: "00005",
        period: M[1],
        request_period: M[0],
        mass_g: "85000.000",
      },
    ],
  });
  let d = cancelSavedTransfer(EMPTY_DRAFTS, "00002", M[1], M[2], "осн 1");
  d = cancelSavedTransfer(d, "00005", M[0], M[1], "осн 2");
  const mixed = build(d, { snapshot: s });
  assert.ok(mixed.ok);
  if (mixed.ok) assert.equal(mixed.payload.reverts_batch_id, undefined);
});

// ─── П.6 (окна 027): версия плана после входов ──────────────────────────────

test("buildPlanVersionPayload: операнды-ссылки, набор входов (снимок + новая пачка), срез записи", () => {
  const s = snap({
    declared_current: [
      { batch_id: 71, direction_code: "Розница", analytic_group_code: "00005", period: M[2], mass_g: "8500.000" },
      { batch_id: 72, direction_code: "Сети", analytic_group_code: "00002", period: M[1], mass_g: "2000.000" },
    ],
    transfers: [
      { batch_id: 71, direction_code: "Итого", analytic_group_code: "00005", period: M[2], request_period: M[1], mass_g: "40000.000" },
    ],
  });
  const r = buildPlanVersionPayload({
    snapshot: s,
    acceptedBatchId: 615,
    locks: [false, true, true],
    ostAssign: M[2],
    clientRef: "ui-42",
    parentBatchId: 27,
  });
  assert.ok(r.ok);
  if (!r.ok) return;
  assert.equal(r.payload.client_ref, "ui-42"); // тот же ключ, что у пачки
  assert.equal(r.payload.capture_id, 412); // слепок-основа снимка
  assert.equal(r.payload.basis_batch_id, 103); // ЭТАЛОН сравнения (не меняется stale-диалогом)
  assert.equal(r.payload.parent_batch_id, 27); // 034/П.2: РОДИТЕЛЬ записи — «Версия»
  // Набор входов (035/П.4 — ОТ ЦЕПОЧКИ): батчи действующих строк (после 035 —
  // scoped-выдача version_batch_id: входы выбранной версии + правки пары) +
  // новая пачка, отсортирован, без дублей
  assert.deepEqual(r.payload.declared_batch_ids, [71, 72, 615]);
  assert.deepEqual(r.payload.months, [...M]);
  assert.deepEqual(r.payload.locks, [false, true, true]);
  assert.equal(r.payload.ost_assign, M[2]);
  // Чисел плана НЕТ — итог считает сервер; identity null — «новый план»
  // (028/П.5: корректировка передаёт identity — тест ниже)
  assert.equal(r.payload.plan_identity, null);
  assert.match(r.payload.comment ?? "", /Версия из экрана после входов/, "034/П.6: комментарий стабилен (без #пачки) — часть ключа");
});

test("buildPlanVersionPayload: без слепка и рассинхрон замков — отказ сборки", () => {
  const noCap = buildPlanVersionPayload({
    snapshot: snap({ snapshot: null }),
    acceptedBatchId: 615,
    locks: [false, true, true],
    ostAssign: null,
    clientRef: "ui-42",
    parentBatchId: 27,
  });
  assert.ok(!noCap.ok);
  if (!noCap.ok) assert.match(noCap.error, /слепок-основа/);

  const badLocks = buildPlanVersionPayload({
    snapshot: snap(),
    acceptedBatchId: 615,
    locks: [true],
    ostAssign: null,
    clientRef: "ui-42",
    parentBatchId: 27,
  });
  assert.ok(!badLocks.ok);
  if (!badLocks.ok) assert.match(badLocks.error, /замки/);
});

test("versionBanner: создана / уже существует (идемпотентный повтор)", () => {
  assert.match(
    versionBanner({ version_id: 31, created: true, row_count: 8, created_at: "2026-12-01T13:05:00" }),
    /Версия плана записана: №31 \(8 строк, черновик\)/,
  );
  assert.match(
    versionBanner({ version_id: 31, created: false, row_count: 8, created_at: "2026-12-01T13:05:00" }),
    /уже существует: №31 от 2026-12-01 13:05.*дубля нет/,
  );
});


// ─── 028/П.5 (REQ-5): запись в корректировке — НОВАЯ ВЕРСИЯ того же плана ────

test("028/П.5: buildPlanVersionPayload несёт plan_identity в режиме корректировки", () => {
  const s = snap();
  const r = buildPlanVersionPayload({
    snapshot: s,
    acceptedBatchId: 615,
    locks: [false, true, true],
    ostAssign: null,
    clientRef: "ref-028",
    parentBatchId: 27,
    planIdentity: "plan-2c9f-028",
  });
  assert.ok(r.ok);
  assert.equal(r.payload.plan_identity, "plan-2c9f-028");
  // Прочие поля — без изменений: identity не меняет срез/операнды записи.
  assert.equal(r.payload.client_ref, "ref-028");
  assert.equal(r.payload.capture_id, 412);
});

test("028/П.5: без identity — NULL (новый план), не undefined", () => {
  const r = buildPlanVersionPayload({
    snapshot: snap(),
    acceptedBatchId: 615,
    locks: [false, true, true],
    ostAssign: null,
    clientRef: "ref-028",
    parentBatchId: 27,
  });
  assert.ok(r.ok);
  assert.strictEqual(r.payload.plan_identity, null, "NULL — identity сгенерирует сервер");
});

test("028/П.5: пустая строка identity — NULL (undefined ?? null, не «»)", () => {
  const r = buildPlanVersionPayload({
    snapshot: snap(),
    acceptedBatchId: 615,
    locks: [false, true, true],
    ostAssign: null,
    clientRef: "ref-028",
    parentBatchId: 27,
    planIdentity: "",
  });
  assert.ok(r.ok);
  assert.strictEqual(r.payload.plan_identity, null);
});

// ─── 032/П.1 (REQ-1): метка формирования на пачке ────────────────────────────

test("034/П.2: метка пачки — пара (ЭТАЛОН, слепок); строки Р-3 несут РОДИТЕЛЯ (разведение)", () => {
  const d = draftCorr(EMPTY_DRAFTS, "Розница", "00005", M[2], 8500, "Дозаявка");
  const r = build(d);
  assert.ok(r.ok);
  if (!r.ok) return;
  // 032/П.1 (наследие): метка формирования — пара (эталон, слепок) экрана —
  // scoped-выдача 032 не меняется.
  assert.strictEqual(r.payload.basis_batch_id, 103, "метка — ЭТАЛОН сравнения (выбранный план)");
  assert.strictEqual(r.payload.capture_id, 412, "метка — слепок-основа витрины");
  // 034/П.2: строки Р-3 несут РОДИТЕЛЯ записи — основу оси (stale-409 по ней),
  // НЕ эталон: живой дефект 15.12 — v28 понёс basis 27 при выбранном v26.
  assert.strictEqual(r.payload.rows[0]!.load_batch_id, 27, "строки — родитель записи");
  assert.strictEqual(r.payload.rows[0]!.capture_id, 412, "строки — слепок той же сессии");
});

test("032/П.1 (наследие): метка — всегда ПОЛНАЯ пара (полуметка с экрана невозможна)", () => {
  // без базиса/слепка buildDeclaredBatch отказывает (блокировки сборки — тест
  // «без базиса / без слепка»), значит поле пары либо оба, либо пачки нет вовсе.
  const d = draftTrf(EMPTY_DRAFTS, "00002", M[0], M[1], 500);
  const r = build(d);
  assert.ok(r.ok);
  if (!r.ok) return;
  const marked = [r.payload.basis_batch_id, r.payload.capture_id];
  assert.ok(marked.every((v) => typeof v === "number"), "оба поля пары — числа");
});

// ─── 036/П.1 (REQ-2): применение fresh_operands из 409 — ТОЛЬКО ось слепка ────

test("036/П.1: load_batch из 409 ИГНОРИРУЕТСЯ — «Версия» (родитель записи) НЕ подменяется", () => {
  // Живой кейс №27 16.12: выбранная не-последняя версия — «основа» записи;
  // 409 по оси «основа-версия» подменял её головой оси (запись уходила в
  // чужую цепочку). Решение В1: «свежего поверх выбора» не существует —
  // применяем ТОЛЬКО слепок, load_batch ответа не участвует.
  const sel = applyFreshOperands(
    { versionId: 28, captureId: 412 },
    {
      load_batch: {
        id: 27,
        loaded_at: "2026-12-14T09:00:00",
        param_year: 2026,
        param_plan_kind: "Оперативный",
      },
    },
  );
  assert.deepStrictEqual(sel, { versionId: 28, captureId: 412 }, "versionId не меняется");
});

test("036/П.1: кейс «выбрана v26, сосед записал v27» — выбор стабилен, оси версии больше нет", () => {
  // Сервер с 036 несёт в 409 только слепок; даже если ответ содержит
  // load_batch (форма прежняя), применяем только слепок: «Версия» остаётся
  // выбранной, повтор записи идёт от неё же — подмены нет.
  const stale = {
    load_batch: {
      id: 27,
      loaded_at: "2026-12-14T09:00:00",
      param_year: 2026,
      param_plan_kind: "Оперативный",
    },
  };
  const applied = applyFreshOperands({ versionId: 26, captureId: 54 }, stale);
  assert.strictEqual(applied.versionId, 26, "«Версия» остаётся выбранной v26");
  assert.strictEqual(applied.captureId, 54, "слепок был свежим — не менялся");
  const retried = applyFreshOperands(applied, null);
  assert.deepStrictEqual(retried, applied, "повторного 409 нет — применять нечего");
});

test("036/П.1: свежий слепок из 409 — слепок на значение ответа, «Версия» не трогается", () => {
  const sel = applyFreshOperands(
    { versionId: 26, captureId: 54 },
    { capture: { capture_id: 55, as_of: "2026-12-14T08:00:00", grain: "summary" } },
  );
  assert.deepStrictEqual(sel, { versionId: 26, captureId: 55 });
});

test("036/П.1: «Базис» (эталон) в выборе ОТСУТСТВУЕТ — stale не может подменить эталон (дефект 15.12)", () => {
  // структура — гарантия: селекция не несёт поля эталона, применить его
  // физически нельзя (stale-409 обновляет только слепок, не Базис/Версию).
  const applied = applyFreshOperands({ versionId: 26, captureId: 54 }, {
    load_batch: { id: 27, loaded_at: "2026-12-14T09:00:00", param_year: 2026, param_plan_kind: "Оперативный" },
  });
  assert.ok(!("basisId" in applied), "поля basisId в выборе нет");
  assert.ok(!("basis" in applied), "поля basis в выборе нет");
});

test("036/П.1: null / пустой / чужеродный ответ — выбор НЕ меняется", () => {
  const cur = { versionId: 26, captureId: 54 };
  assert.deepStrictEqual(applyFreshOperands(cur, null), cur, "fresh null");
  assert.deepStrictEqual(applyFreshOperands(cur, {}), cur, "пустой объект — операндов нет");
  // e.freshOperands приходит как unknown: чужеродная форма не ломает экран
  const foreign1 = { load_batch: { id: "27" } } as unknown as Parameters<typeof applyFreshOperands>[1];
  assert.deepStrictEqual(applyFreshOperands(cur, foreign1), cur, "id строкой — не число, не применяем");
  const foreign2 = { capture: { capture_id: null } } as unknown as Parameters<typeof applyFreshOperands>[1];
  assert.deepStrictEqual(applyFreshOperands(cur, foreign2), cur, "capture_id null — не применяем");
});

// ─── 035: чистые правила экрана «Версии» (П.2/П.3/П.4, REQ-2/3/4) ─────────────

test("035/П.3: режим = (базис, версия) — слепок НЕ участвует; identity → «Корректировка №X»", () => {
  const corr = modeOfVersion({ load_batch_id: 28, plan_version_id: 7, plan_identity: "abc" });
  assert.equal(corr.isCorrection, true);
  assert.equal(corr.text, "Корректировка №7", "бейдж короткий (полный текст — тултип, 035/П.6)");
  assert.equal(corr.identity, "abc", "запись — новая версия ТОГО ЖЕ плана");
  // строгость v8 снята: параметра-слепка у функции НЕТ (структурная гарантия)
  const fresh = modeOfVersion({ load_batch_id: 28, plan_version_id: 7, plan_identity: "abc" });
  assert.equal(fresh.isCorrection, true, "режим не зависит от слепка — тот же вход, тот же режим");
  assert.deepEqual(modeOfVersion(null), { isCorrection: false, text: "Новый план", identity: null }, "«— новая» — новый план");
  assert.deepEqual(
    modeOfVersion({ load_batch_id: 99, plan_version_id: null, plan_identity: null }),
    { isCorrection: false, text: "Новый план", identity: null },
    "файловая (заголовка нет) — новый план",
  );
});

test("035/П.2: versionScopeParams — выбранная версия/«— новая»/дефолт сервера", () => {
  assert.deepEqual(versionScopeParams(false, null), {}, "селект не трогали — серверный дефолт (последняя под базисом)");
  assert.deepEqual(versionScopeParams(true, 27), { version_batch_id: 27 }, "ручная версия — scoped её входов");
  assert.deepEqual(versionScopeParams(true, null), { version_is_new: true }, "«— новая» — чистый лист (набор не воспроизводится)");
});

test("035/П.4: parentForNewVersion — версия; «— новая»: цепочка под базисом, затем эталон оси", () => {
  const under = [{ load_batch_id: 28 }, { load_batch_id: 25 }];
  const versions = [{ load_batch_id: 26 }, { load_batch_id: 22 }];
  assert.equal(parentForNewVersion(27, under, versions), 27, "выбранная версия — родитель");
  assert.equal(parentForNewVersion(null, under, versions), 28, "«— новая» с цепочкой — её последний батч (не отфильтрованная ось!)");
  assert.equal(parentForNewVersion(null, [], versions), 26, "цепочки нет — свежий эталон оси (согласованный/файл)");
  assert.equal(parentForNewVersion(null, null, null), null, "ни версий, ни эталонов — null");
});


// Тесты чистых хелперов тулбара витрины: 028 — селект слепка (лейблы,
// подсветка plan_count, «есть свежее»), статусы/«Согласовать»; 032/П.3 —
// несохранённое формирование; 034/П.1 — тройка полей (форматы меток,
// статусы-точки, состав списка «Версии»), 034/П.5 — слепок-список; 035/П.6 —
// КОМПАКТНЫЕ метки шапки одной строкой («v26»/«v27 файл», «15.12 06:03» —
// полная строка в full/renderOption; точка статуса — у поля, 033/REQ-7б), 035/П.5 — синтез опции «Версии» из 409
// fresh_load_batch (черновик вне отфильтрованной оси). node --test — паттерн
// saveflow.test.ts 027.

import assert from "node:assert/strict";
import test from "node:test";

import {
  canApproveDraft,
  captureIsStale,
  captureSelectOptions,
  NEW_VERSION_VALUE,
  pickUnsavedFormation,
  statusDot,
  STATUS_WORD,
  snapshotCaptureList,
  versionHasFresher,
  versionListOptions,
  versionSelectOptions,
  type BasisVersionEntry,
  type CaptureListEntry,
  type FreshVersionEntry,
} from "./toolbarOptions.ts";

const cap = (id: number, as_of: string, rows: number, plans: number): CaptureListEntry => ({
  capture_id: id,
  as_of,
  row_count: rows,
  plan_count: plans,
});

const ver = (
  id: number,
  as_of: string | null,
  loaded_at: string,
  capture_id: number | null,
  plan_status: string | null,
): BasisVersionEntry => ({
  load_batch_id: id,
  as_of,
  loaded_at,
  capture_id,
  plan_status,
});

// ─── 034/П.5 (REQ-5): метка слепка — без счётчика строк, дата + ВРЕМЯ ───────

test("035/П.6: свёрнутая метка слепка — «дд.мм чч:мм» (сл.NN — в full и пункте), счётчика строк нет", () => {
  const opts = captureSelectOptions([
    cap(54, "2026-12-08T06:03", 12345, 1),
    cap(53, "2026-12-07", 999, 0),
  ]);
  assert.equal(opts[0].label, "08.12 06:03", "компактная метка шапки (ширина ~110)");
  assert.equal(opts[0].full, "сл.54 · 08.12 · 06:03", "полная строка пункта/тултипа — со сл.NN");
  assert.equal(opts[1].label, "07.12", "as_of без времени — метка без времени");
  assert.equal(opts[1].full, "сл.53 · 07.12");
  assert.ok(!opts[0].label.includes("стр"), "счётчик строк из метки убран (034/П.5)");
  assert.ok(!opts[0].label.includes("12 345"), "числа строк в метке нет");
  assert.equal(opts[0].value, "54");
});

test("034/П.1 → 035/П.6: все метки опций — ОДНОЙ строкой (без переносов)", () => {
  const opts = captureSelectOptions([cap(54, "2026-12-08T06:03", 1, 2)]);
  const vers = versionSelectOptions([ver(26, "2026-11-14", "2026-11-14T09:00", 54, "agreed")]);
  for (const o of [...opts, ...vers]) {
    assert.ok(!o.label.includes("\n"), `метка однострочная: ${o.label}`);
    if ("full" in o) assert.ok(!o.full.includes("\n"), `полная строка однострочная: ${o.full}`);
  }
});

test("028/П.3: plan_count в опции — точка «есть план» в renderOption", () => {
  const opts = captureSelectOptions([cap(54, "2026-12-08", 100, 2), cap(53, "2026-12-07", 100, 0)]);
  assert.equal(opts[0].plan_count, 2, "план_count ≠ 0 — опция подсвечивается + точка ●");
  assert.equal(opts[1].plan_count, 0, "без планов — обычная опция");
});

test("028/П.3: «есть свежее» — только НЕпоследний слепок; мягкий, не блокер", () => {
  const caps = [cap(54, "2026-12-08", 1, 0), cap(53, "2026-12-07", 1, 0), cap(52, "2026-12-06", 1, 0)];
  assert.equal(captureIsStale(caps, 54), false, "последний — свежий, индикатора нет");
  assert.equal(captureIsStale(caps, 53), true, "не-последний — «есть свежее»");
  assert.equal(captureIsStale(caps, null), false, "слепка нет (null) — не сравнивать");
  assert.equal(captureIsStale([], 54), false, "пустой список — не сравнивать");
});

// ─── 036/П.2 (REQ-3): мягкая точка «есть свежая версия» ─────────────────────

test("036/П.2: versionHasFresher — в versions_under есть версии свежее выбранной", () => {
  const under = [
    ver(28, "2026-12-15", "2026-12-15T09:00", 55, "draft"),
    ver(25, "2026-12-10", "2026-12-10T09:00", 54, "agreed"),
  ];
  assert.equal(versionHasFresher(under, 25), true, "выбрана v25 — v28 свежее (loaded_at позже)");
  assert.equal(versionHasFresher(under, 28), false, "выбрана последняя v28 — точки нет");
  assert.equal(versionHasFresher(under, null), false, "«— новая» — не сравнивать");
  assert.equal(versionHasFresher([], 25), false, "пустой список — не сравнивать");
  assert.equal(versionHasFresher(under, 99), false, "выбранной нет в списке (чужой базис) — не сравнивать");
  assert.equal(
    versionHasFresher(
      [
        ver(30, "2026-12-15", "2026-12-15T09:00", 55, "draft"),
        ver(29, "2026-12-15", "2026-12-15T09:00", 54, "agreed"),
      ],
      30,
    ),
    false,
    "равные loaded_at — не «свежее» (строго позже)",
  );
});

// ─── 034/П.1 (REQ-1): статусы-точки, метки «Базис»/«Версия» ─────────────────

test("034/П.1: точка статуса — ⬤ согласован / ⬡ черновик / файловая без точки; слово — тултип", () => {
  assert.equal(statusDot("agreed"), "⬤");
  assert.equal(statusDot("draft"), "⬡");
  assert.equal(statusDot(null), "", "файловая версия — заголовка нет, точки нет");
  assert.equal(STATUS_WORD.agreed, "согласован");
  assert.equal(STATUS_WORD.draft, "черновик");
});

test("035/П.6 → 033/REQ-7б: свёрнутая метка версии — «vNN»/«vNN файл» (точка статуса — У ПОЛЯ), полные поля для пункта", () => {
  const opts = versionSelectOptions([
    ver(103, "2026-11-20", "2026-11-21T10:00", 54, "draft"),
    ver(101, "2026-11-13", "2026-11-14T10:00", 53, "agreed"),
    ver(99, null, "2026-11-07T10:00", null, null),
  ]);
  // 033/REQ-7б: точку из СТРОКИ метки убрали (в инпуте она была чёрным текстом);
  // зелёная/серая точка рендерится у поля селекта (Toolbar, .fp-dot-s).
  assert.equal(opts[0].label, "v103");
  assert.equal(opts[1].label, "v101");
  assert.ok(!opts[0].label.includes("⬡"), "точка черновика — не в метке (у поля)");
  assert.ok(!opts[1].label.includes("⬤"), "точка согласованного — не в метке (у поля)");
  assert.equal(opts[2].label, "v99 файл", "файловая — пометка «файл», БЕЗ точки статуса (035/П.1)");
  assert.equal(opts[0].status, "draft", "статус — полем: точку у поля рисует Toolbar");
  // renderOption рисует полную строку из полей: «vNN · дд.мм.гг · сл.NN [· файл]»
  assert.equal(opts[0].when, "20.11.26");
  assert.equal(opts[0].capture_id, 54);
  assert.equal(opts[0].status, "draft");
  assert.equal(opts[0].value, "103");
  assert.equal(opts[2].capture_id, null, "файловая — без слепка-основы");
});

// ─── 034/П.1/П.2 (REQ-1): состав списка «Версии» ────────────────────────────

test("034/П.1: список «Версии» — «— новая (чистый лист)» ПЕРВОЙ строкой, затем версии базиса", () => {
  const under = [ver(28, "2026-12-15", "2026-12-15T09:00", 55, "draft"), ver(25, "2026-12-10", "2026-12-10T09:00", 54, "agreed")];
  const opts = versionListOptions(under, 28, []);
  assert.equal(opts[0].value, NEW_VERSION_VALUE);
  assert.equal(opts[0].label, "новая", "свёрнутая метка «новой» — приглушённо на селекте");
  assert.equal(opts[0].isNew, true, "renderOption развернёт «— новая (чистый лист)»");
  assert.deepEqual(
    opts.slice(1).map((o) => o.value),
    ["28", "25"],
    "версии под эталоном, новые сверху (серверский порядок)",
  );
});

test("034/П.2: stale-переключение на версию НЕ под эталоном — опция синтезируется из оси", () => {
  const under = [ver(28, "2026-12-15", "2026-12-15T09:00", 55, "draft")];
  const axis = [ver(27, "2026-12-14", "2026-12-14T09:00", 55, "draft"), ver(26, "2026-11-14", "2026-11-14T09:00", 54, "agreed")];
  const opts = versionListOptions(under, 27, axis);
  assert.deepEqual(
    opts.map((o) => o.value),
    [NEW_VERSION_VALUE, "28", "27"],
    "действующая v27 (свежая версия оси, не под эталоном) — в списке, селект не пуст",
  );
  assert.equal(opts[2].label, "v27", "метка без точки — точка у поля (033/REQ-7б)");
});

// ─── 035/П.5 (REQ-5): синтез опции «Версии» из 409 fresh_load_batch ──────────

test("035/П.5: свежая версия 409 — ЧЕРНОВИК вне отфильтрованной оси: опция синтезируется из extra (fresh_load_batch)", () => {
  // 035/П.1: список оси — только согласованные+файловые; свежая v32 (черновик
  // под чужим базисом) в нём НЕТ — после применения fresh_operands селект без
  // синтеза показал бы пусто.
  const under = [ver(28, "2026-12-15", "2026-12-15T09:00", 55, "draft")];
  const axis = [ver(26, "2026-11-14", "2026-11-14T09:00", 54, "agreed")];
  const extra: FreshVersionEntry = { load_batch_id: 32, loaded_at: "2026-12-16T10:00" };
  const opts = versionListOptions(under, 32, axis, extra);
  assert.deepEqual(
    opts.map((o) => o.value),
    [NEW_VERSION_VALUE, "28", "32"],
    "действующая v32 из 409 — в списке (синтез из fresh_load_batch)",
  );
  assert.equal(opts[2].label, "v32", "метка синтезированной опции — компактная, без статуса");
  assert.equal(opts[2].when, "16.12.26", "дата — от loaded_at ответа");
  assert.equal(opts[2].status, null, "статус ответа не несёт — точки нет");
});

test("035/П.5: extra НЕ совпадает с действующей — синтеза нет; совпадает с осью — ось приоритетнее", () => {
  const under = [ver(28, "2026-12-15", "2026-12-15T09:00", 55, "draft")];
  const axis = [ver(26, "2026-11-14", "2026-11-14T09:00", 54, "agreed")];
  const extra: FreshVersionEntry = { load_batch_id: 99, loaded_at: "2026-12-16T10:00" };
  assert.deepEqual(
    versionListOptions(under, 28, axis, extra).map((o) => o.value),
    [NEW_VERSION_VALUE, "28"],
    "действующая в списке — extra не приписывается",
  );
  const inAxis: FreshVersionEntry = { load_batch_id: 26, loaded_at: "2026-11-14T09:00" };
  const opts = versionListOptions(under, 26, axis, inAxis);
  assert.ok(!opts.slice(1).some((o) => o.label === "v26" && o.status == null), "v26 из оси (agreed, с точкой) — не замещается синтезом без статуса");
  assert.deepEqual(opts.map((o) => o.value), [NEW_VERSION_VALUE, "28", "26"]);
});

test("034/П.1: действующая под эталоном — синтеза нет; нет версий — одна «— новая»", () => {
  const under = [ver(28, "2026-12-15", "2026-12-15T09:00", 55, "draft")];
  const axis = [ver(27, "2026-12-14", "2026-12-14T09:00", 55, "draft")];
  const opts = versionListOptions(under, 28, axis);
  assert.deepEqual(opts.map((o) => o.value), [NEW_VERSION_VALUE, "28"], "v28 уже в списке — дубля нет");
  assert.deepEqual(versionListOptions([], null, axis).map((o) => o.value), [NEW_VERSION_VALUE], "нет сохранённых — только «— новая»");
});

test("034/П.1: действующей нет в выдаче оси — синтеза нет (за пределами выдачи)", () => {
  const opts = versionListOptions([], 999, [ver(27, "2026-12-14", "2026-12-14T09:00", 55, "draft")]);
  assert.deepEqual(opts.map((o) => o.value), [NEW_VERSION_VALUE], "неизвестный id не синтезируется");
});

// ─── 034/П.5 (REQ-5): состав слепок-списка ──────────────────────────────────

test("034/П.5: состав — последний + слепок выбранной версии + ещё с датой ПОЗЖЕ базиса", () => {
  // базис 14.11: позже него 412 (17.11), 411 (16.11); 410 (13.11) и 409 (12.11) — исторические
  const captures = [
    cap(412, "2026-11-17T09:40", 10, 2),
    cap(411, "2026-11-16T09:40", 10, 0),
    cap(410, "2026-11-13T09:40", 10, 0),
    cap(409, "2026-11-12T09:40", 10, 1),
  ];
  const list = snapshotCaptureList(captures, { basisAsOf: "2026-11-14", versionCaptureId: 409 });
  assert.deepEqual(
    list.map((c) => c.capture_id),
    [412, 409, 411],
    "последний и слепок версии — ВСЕГДА (409 старше базиса, но выбранная версия), ещё — только позже базиса",
  );
});

test("034/П.5: тот же день, что базис — кандидат «ещё» ВЫРЕЗАЕТСЯ (строго позже даты), последний — всегда", () => {
  const captures = [cap(412, "2026-11-14T09:40", 10, 0), cap(411, "2026-11-14T06:00", 10, 0)];
  const list = snapshotCaptureList(captures, { basisAsOf: "2026-11-14", versionCaptureId: null });
  assert.deepEqual(
    list.map((c) => c.capture_id),
    [412],
    "дата слепка не позже даты базиса — исторический; последний входит всегда",
  );
});

test("034/П.5: итог ≤5; слепок версии вне серверной пятёрки не показывается", () => {
  const captures = [
    cap(1, "2026-11-20T09:40", 10, 0),
    cap(2, "2026-11-19T09:40", 10, 0),
    cap(3, "2026-11-18T09:40", 10, 0),
    cap(4, "2026-11-17T09:40", 10, 0),
    cap(5, "2026-11-16T09:40", 10, 0),
  ];
  const list = snapshotCaptureList(captures, { basisAsOf: "2026-11-10", versionCaptureId: 777 });
  assert.equal(list.length, 5, "лимит 5");
  assert.ok(!list.some((c) => c.capture_id === 777), "слепок версии вне пятёрки — грань выдачи сервера");
});

test("034/П.5: базиса нет (basisAsOf null) — фильтр не режет; пустой список — пусто", () => {
  const captures = [cap(412, "2026-11-17T09:40", 10, 0), cap(409, "2026-11-12T09:40", 10, 0)];
  const list = snapshotCaptureList(captures, { basisAsOf: null, versionCaptureId: null });
  assert.equal(list.length, 2, "без эталона — исторические не вырезаются");
  assert.deepEqual(snapshotCaptureList([], { basisAsOf: "2026-11-14", versionCaptureId: 409 }), []);
});

// ─── 028/П.6 (REQ-6): «Согласовать» ─────────────────────────────────────────

test("028/П.6: «Согласовать» доступна только живому черновику", () => {
  assert.equal(canApproveDraft({ plan_version_id: 7, plan_status: "draft" }), true, "черновик — кнопка есть");
  assert.equal(
    canApproveDraft({ plan_version_id: 7, plan_status: "agreed" }),
    false,
    "согласованный — нет (повтор бессмысленен)",
  );
  assert.equal(canApproveDraft({ plan_version_id: null, plan_status: null }), false, "файловая версия — нет (заголовка нет)");
  assert.equal(canApproveDraft(null), false, "версии нет — нет");
});

// ─── 032/П.3 (REQ-3): несохранённое формирование — индикатор ────────────────

test("032/П.3: чужая пара — индикатор на неё (переход одним кликом), свежие первыми", () => {
  const f = pickUnsavedFormation(
    [
      { basis_batch_id: 103, capture_id: 412 },
      { basis_batch_id: 100, capture_id: 410 },
    ],
    { basis: 102, capture: 411 },
  );
  assert.deepStrictEqual(f, { basis_batch_id: 103, capture_id: 412 }, "первая НЕ текущая — сервер отдал свежей первой");
});

test("032/П.3: стоим на своём несохранённом — null, индикатор скрыт (scoped-выдача уже показывает его входы)", () => {
  const f = pickUnsavedFormation([{ basis_batch_id: 102, capture_id: 411 }], {
    basis: 102,
    capture: 411,
  });
  assert.strictEqual(f, null);
});

test("032/П.3: первый — свой, второй — чужой: свой пропускается, индикатор на чужой", () => {
  const f = pickUnsavedFormation(
    [
      { basis_batch_id: 102, capture_id: 411 },
      { basis_batch_id: 103, capture_id: 412 },
    ],
    { basis: 102, capture: 411 },
  );
  assert.deepStrictEqual(f, { basis_batch_id: 103, capture_id: 412 });
});

test("032/П.3: список пуст — null (демо-снимок: индикатор скрыт)", () => {
  assert.strictEqual(pickUnsavedFormation([], { basis: 102, capture: 411 }), null);
});

test("032/П.3: текущее — по ФАКТУ снимка, не по UI-состоянию (basis null = «последняя» ≠ выбранный)", () => {
  const f = pickUnsavedFormation([{ basis_batch_id: 103, capture_id: 412 }], {
    basis: null,
    capture: 412,
  });
  assert.deepStrictEqual(f, { basis_batch_id: 103, capture_id: 412 }, "базис-факт не совпал — пара чужая");
});

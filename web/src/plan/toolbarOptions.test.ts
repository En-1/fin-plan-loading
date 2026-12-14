// Тесты чистых хелперов тулбара (028/Э2-1): П.3 селект слепка (лейблы, подсветка
// plan_count, «есть свежее»), П.4 статусы базиса (лейблы версий), П.6 доступность
// «Согласовать» (живой черновик). node --test — паттерн saveflow.test.ts 027.

import assert from "node:assert/strict";
import test from "node:test";

import {
  basisSelectOptions,
  canApproveDraft,
  captureIsStale,
  captureSelectOptions,
  pickUnsavedFormation,
  type CaptureListEntry,
} from "./toolbarOptions.ts";

const cap = (id: number, as_of: string, rows: number, plans: number): CaptureListEntry => ({
  capture_id: id,
  as_of,
  row_count: rows,
  plan_count: plans,
});

// ─── П.3 (REQ-3, чек-лист 33): селект слепка ──────────────────────────────────

test("028/П.3: лейбл слепка — id, дата dd.mm, число строк с разрядами", () => {
  const opts = captureSelectOptions([
    cap(54, "2026-12-08", 12345, 1),
    cap(53, "2026-12-07", 999, 0),
  ]);
  assert.equal(opts[0].label, "сл.54 · 08.12 · 12 345 стр");
  assert.equal(opts[1].label, "сл.53 · 07.12 · 999 стр");
  assert.equal(opts[0].value, "54");
});

test("028/П.3: plan_count в опции — подсветка «по этому слепку уже есть план»", () => {
  const opts = captureSelectOptions([cap(54, "2026-12-08", 100, 2), cap(53, "2026-12-07", 100, 0)]);
  assert.equal(opts[0].plan_count, 2, "план_count ≠ 0 — опция подсвечивается (renderOption)");
  assert.equal(opts[1].plan_count, 0, "без планов — обычная опция");
});

test("028/П.3: «есть свежее» — только НЕпоследний слепок; мягкий, не блокер", () => {
  const caps = [cap(54, "2026-12-08", 1, 0), cap(53, "2026-12-07", 1, 0), cap(52, "2026-12-06", 1, 0)];
  assert.equal(captureIsStale(caps, 54), false, "последний — свежий, индикатора нет");
  assert.equal(captureIsStale(caps, 53), true, "не-последний — «есть свежее»");
  assert.equal(captureIsStale(caps, null), false, "слепка нет (null) — не сравнивать");
  assert.equal(captureIsStale([], 54), false, "пустой список — не сравнивать");
});

// ─── П.4 (REQ-4, чек-лист 34): статусы базиса ────────────────────────────────

test("028/П.4: лейбл версии — слепок-основа, дата, статус (черновик/согласован/файловая)", () => {
  const opts = basisSelectOptions([
    {
      load_batch_id: 103,
      as_of: "2026-11-20",
      loaded_at: "2026-11-21T10:00:00",
      capture_id: 54,
      plan_status: "draft",
    },
    {
      load_batch_id: 101,
      as_of: "2026-11-13",
      loaded_at: "2026-11-14T10:00:00",
      capture_id: 53,
      plan_status: "agreed",
    },
    {
      load_batch_id: 99,
      as_of: null,
      loaded_at: "2026-11-07T10:00:00",
      capture_id: null,
      plan_status: null,
    },
  ]);
  assert.equal(opts[0].label, "базис v103 · 20.11.26 · сл.54 · черновик");
  assert.equal(opts[1].label, "базис v101 · 13.11.26 · сл.53 · согласован");
  // Файловая версия: без as_of — дата от loaded_at (dd.mm.yy), без слепка и статуса.
  assert.equal(opts[2].label, "базис v99 · 07.11.26");
  assert.equal(opts[0].value, "103");
});

// ─── П.6 (REQ-6, чек-лист 36): «Согласовать» ─────────────────────────────────

test("028/П.6: «Согласовать» доступна только живому черновику", () => {
  assert.equal(
    canApproveDraft({ plan_version_id: 7, plan_status: "draft" }),
    true,
    "черновик — кнопка есть",
  );
  assert.equal(
    canApproveDraft({ plan_version_id: 7, plan_status: "agreed" }),
    false,
    "согласованный — нет (повтор бессмысленен)",
  );
  assert.equal(
    canApproveDraft({ plan_version_id: null, plan_status: null }),
    false,
    "файловая версия — нет (заголовка нет)",
  );
  assert.equal(canApproveDraft(null), false, "базиса нет — нет");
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

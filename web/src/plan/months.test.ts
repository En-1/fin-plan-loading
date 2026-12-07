// Тесты месячной сетки и умолчаний окна (REQ-1, В1 живой приёмки 26.11):
// дефолт окна = прошлый месяц + горизонт 4 (данные: прошлый + 3 = текущий + 2),
// видимые колонки = месяцы от текущего (прошлый — без колонки), замки —
// закрыто всё ≤ текущего. node:test, чистая логика дат.

import { test } from "node:test";
import assert from "node:assert/strict";

import {
  addMonths,
  currentMonthKey,
  defaultLocks,
  defaultVisibleMonths,
  defaultWindowStart,
  nextMonthInWindow,
} from "./months.ts";

/** 26.11.2026 — день живой приёмки владельца (окно окт–янв: показ ноя–дек–янв). */
const NOW = new Date(2026, 10, 26);

test("В1: дефолт окна — прошлый месяц; окно данных = прошлый + 3 = текущий + 2", () => {
  assert.equal(currentMonthKey(NOW), "2026-11-01");
  assert.equal(defaultWindowStart(NOW), "2026-10-01");
  const window4 = [0, 1, 2, 3].map((d) => addMonths(defaultWindowStart(NOW), d));
  assert.deepEqual(window4, ["2026-10-01", "2026-11-01", "2026-12-01", "2027-01-01"]);
  assert.equal(window4[3], addMonths(currentMonthKey(NOW), 2)); // янв = тек + 2
});

test("В1: видимые колонки = текущий + 2; прошлый месяц — в данных, без колонки", () => {
  const months = [0, 1, 2, 3].map((d) => addMonths("2026-10-01", d)); // окт..янв
  assert.deepEqual(defaultVisibleMonths(months, NOW), [1, 2, 3]); // ноя, дек, янв
  // горизонт 3 (окно прошлый + 2): видимые = тек + 1
  const months3 = [0, 1, 2].map((d) => addMonths("2026-10-01", d));
  assert.deepEqual(defaultVisibleMonths(months3, NOW), [1, 2]);
  // окно целиком в прошлом — последний месяц окна; пустое окно — пусто
  const past = [0, 1].map((d) => addMonths("2026-08-01", d));
  assert.deepEqual(defaultVisibleMonths(past, NOW), [1]);
  assert.deepEqual(defaultVisibleMonths([], NOW), []);
});

test("В1: замки по умолчанию — закрыто всё ≤ текущего (прошлый тоже закрыт)", () => {
  const months = [0, 1, 2, 3].map((d) => addMonths("2026-10-01", d));
  assert.deepEqual(defaultLocks(months, NOW), [false, false, true, true]);
});

test("П.1 (026): замки-инверсия — true = ОТКРЫТ; первый открытый = декабрь (месяц отнесения)", () => {
  const months = [0, 1, 2, 3].map((d) => addMonths("2026-10-01", d)); // окт..янв, «сегодня» 30.11
  const locks = defaultLocks(months, NOW);
  // Регресс дефекта 30.11: страница вычисляла замок сама как m <= currentMonthKey()
  // (true = ЗАКРЫТ в её трактовке) — «открыты» были окт/ноя вместо дек/янв. Единая
  // семантика (страница/таблицы/формулы/чипы): true = открыт → открыты дек+янв;
  // инверсная формула страницы — ровно обратная маска.
  const inverted = months.map((m) => m <= currentMonthKey(NOW));
  assert.deepEqual(locks, [false, false, true, true]);
  assert.deepEqual(locks.map((v) => !v), inverted);
  // Дефолт месяца отнесения остатков и формула M0+M1 — от настоящего первого
  // открытого месяца: декабрь, а не октябрь.
  const fo = locks.indexOf(true);
  assert.equal(fo, 2);
  assert.equal(months[fo], "2026-12-01");
});

test("addMonths через границу года и внутри", () => {
  assert.equal(addMonths("2026-12-01", 1), "2027-01-01");
  assert.equal(addMonths("2027-01-01", -1), "2026-12-01");
  assert.equal(addMonths("2026-11-01", -1), "2026-10-01");
});

test("П.3 (030): nextMonthInWindow — X+1 в окне и открыт; вне окна или закрыт — пара недоступна", () => {
  const months = ["2026-10-01", "2026-11-01", "2026-12-01", "2027-01-01"];
  const locks = [false, false, true, true]; // окт/ноя закрыты, дек/янв открыты
  // X=ноя → X+1=дек: в окне и открыт — кнопка ⟲ доступна
  assert.deepEqual(nextMonthInWindow(months, locks, 1), { key: "2026-12-01", open: true });
  // X=дек → X+1=янв: открыт
  assert.deepEqual(nextMonthInWindow(months, locks, 2), { key: "2027-01-01", open: true });
  // X=янв (последний месяц окна) → фев вне окна: кнопка скрыта, маркер-подсказка
  assert.deepEqual(nextMonthInWindow(months, locks, 3), { key: null, open: false });
  // X+1 в окне, но закрыт замком (дек закрыт) — пара недоступна
  assert.deepEqual(nextMonthInWindow(months, [false, false, false, true], 1), {
    key: "2026-12-01",
    open: false,
  });
});

// Тест на встроенном раннере Node (`node --test`), без новых npm-пакетов (research.md R5):
// `web/package.json` не содержит тестового фреймворка, а Node v24+ запускает `.ts`-файлы и
// `node:test` нативно. Запуск: `node --test web/src/planColumns.test.ts`.

import { test } from "node:test";
import assert from "node:assert/strict";

import {
  formatMeasureValue,
  measureColumnsForIndicators,
  type IndicatorMeasureDictItem,
  type MeasureDictItem,
} from "./planColumns.ts";

const MEASURES: MeasureDictItem[] = [
  { code: "mass_g", name: "Масса, г", unit: "грамм", is_additive: true, is_active: true },
  { code: "revenue", name: "Выручка", unit: "рубль", is_additive: true, is_active: true },
  { code: "margin", name: "Маржа", unit: "рубль", is_additive: true, is_active: true },
  {
    code: "turnover_months",
    name: "Оборачиваемость, мес",
    unit: "месяц",
    is_additive: false,
    is_active: true,
  },
];

const INDICATOR_MEASURES: IndicatorMeasureDictItem[] = [
  { indicator_code: "План выпуска", measure_codes: ["mass_g"] },
  { indicator_code: "План остатков", measure_codes: ["mass_g"] },
  { indicator_code: "План оборачиваемости", measure_codes: ["turnover_months"] },
  { indicator_code: "План продаж", measure_codes: ["mass_g", "revenue", "margin"] },
];

test("один показатель — только его объявленные меры, в порядке measures", () => {
  const result = measureColumnsForIndicators(MEASURES, INDICATOR_MEASURES, ["План продаж"]);
  assert.deepEqual(
    result.map((m) => m.code),
    ["mass_g", "revenue", "margin"],
  );
});

test("показатель с одной мерой — ровно одна колонка", () => {
  const result = measureColumnsForIndicators(MEASURES, INDICATOR_MEASURES, [
    "План оборачиваемости",
  ]);
  assert.deepEqual(
    result.map((m) => m.code),
    ["turnover_months"],
  );
});

test("смешанные показатели — все меры целиком, независимо от объявлений", () => {
  const result = measureColumnsForIndicators(MEASURES, INDICATOR_MEASURES, [
    "План выпуска",
    "План продаж",
  ]);
  assert.deepEqual(
    result.map((m) => m.code),
    ["mass_g", "revenue", "margin", "turnover_months"],
  );
});

test("пустой набор показателей — тот же результат, что смешанный (вырожденный случай)", () => {
  const result = measureColumnsForIndicators(MEASURES, INDICATOR_MEASURES, []);
  assert.equal(result.length, 4);
});

test("readiness-критерий 6 / INV-1: подмена ОБЪЯВЛЕНИЯ меняет состав, а не имя показателя", () => {
  // Гипотетически «План остатков» дополнительно объявляет revenue — состав столбцов обязан
  // последовать за ДАННЫМИ, а не остаться прежним из-за проверки конкретного имени показателя.
  const swapped: IndicatorMeasureDictItem[] = [
    { indicator_code: "План остатков", measure_codes: ["mass_g", "revenue"] },
  ];
  const result = measureColumnsForIndicators(MEASURES, swapped, ["План остатков"]);
  assert.deepEqual(
    result.map((m) => m.code),
    ["mass_g", "revenue"],
  );
});

test("показатель без единой объявленной меры — пустой результат, не все четыре по умолчанию", () => {
  const declaration: IndicatorMeasureDictItem[] = [
    { indicator_code: "План выпуска", measure_codes: [] },
  ];
  const result = measureColumnsForIndicators(MEASURES, declaration, ["План выпуска"]);
  assert.equal(result.length, 0);
});

test("formatMeasureValue: null/undefined — пустая ячейка, не «0»", () => {
  assert.equal(formatMeasureValue(null), "");
  assert.equal(formatMeasureValue(undefined), "");
});

test("formatMeasureValue: разделитель разрядов и 2 знака после запятой", () => {
  assert.equal(formatMeasureValue("2110152.76"), "2 110 152,76");
  assert.equal(formatMeasureValue("0"), "0,00");
  assert.equal(formatMeasureValue("-12.5"), "-12,50");
});

// Правило Р2/Р4 состава колонок мер (F9.3) — зеркало `queries.select_measure_columns` на
// бэкенде (specs/012-interfeys-mery-vid-dogovora/contracts/measure-column-selection-rule.md).
// Один и тот же алгоритм реализован дважды (Python/TypeScript), потому что нет общего рантайма
// (research.md R4) — оба читают ОДИН И ТОТ ЖЕ снимок `measure`/`indicator_measure` из
// `/dictionaries`, ни один не проверяет имя показателя (INV-1 контракта).

export interface MeasureDictItem {
  code: string;
  name: string;
  unit: string;
  is_additive: boolean;
  is_active: boolean;
}

export interface IndicatorMeasureDictItem {
  indicator_code: string;
  measure_codes: string[];
}

/**
 * Состав столбцов мер для набора показателей, фактически присутствующих в выборке.
 *
 * - Ровно один показатель в `indicatorCodes` → только меры, объявленные ИМЕННО ему
 *   (пересечение с `indicatorMeasures`), в порядке `measures` на входе.
 * - Ноль или больше одного показателя → ВСЕ меры из `measures`, в их порядке.
 *
 * Правило НЕ проверяет имя показателя ни в одной ветке — тест обязан подменять
 * `indicatorMeasures`, а не варьировать `indicatorCodes`, чтобы доказать это (INV-1).
 */
export function measureColumnsForIndicators(
  measures: MeasureDictItem[],
  indicatorMeasures: IndicatorMeasureDictItem[],
  indicatorCodes: string[],
): MeasureDictItem[] {
  const distinct = new Set(indicatorCodes);
  if (distinct.size !== 1) {
    return [...measures];
  }

  const onlyIndicator = [...distinct][0];
  const declared = new Set(
    indicatorMeasures.find((entry) => entry.indicator_code === onlyIndicator)?.measure_codes ?? [],
  );
  return measures.filter((m) => declared.has(m.code));
}

/**
 * Отображение значения меры на экране (research.md R7): разделитель разрядов + 2 знака для ЛЮБОЙ
 * из четырёх мер (не только денежных — единое правило проще одного для денег и другого для массы/
 * оборачиваемости). `null`/`undefined` — пустая ячейка (Р6, FR-009), НЕ "0" и не "0,00".
 */
export function formatMeasureValue(value: string | null | undefined): string {
  if (value === null || value === undefined) {
    return "";
  }
  // `value` — сериализованный Decimal (строка, не число, именно ради точности — как и везде в
  // api.ts). `Number()` здесь единственное место фронтенда, где она приносится в жертву отображению
  // (найдено /speckit-review, N8, тот же компромисс, что `export.py::_cell_value` уже документирует
  // для xlsx): выше предела `2^53` результат может визуально исказиться. Ширина `DECIMAL(18,2)`
  // теоретически такое значение допускает, практических данных такого порядка в проекте нет.
  const num = Number(value);
  if (Number.isNaN(num)) {
    return value;
  }
  return num.toLocaleString("ru-RU", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

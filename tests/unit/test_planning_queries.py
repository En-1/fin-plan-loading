"""`select_measure_columns` — правило Р2/Р4 состава колонок мер (F9.3).

Контракт: `specs/012-interfeys-mery-vid-dogovora/contracts/measure-column-selection-rule.md`.
Чистая функция без БД — обе входные коллекции уже в форме, которую отдаёт
`plan_output_dictionaries()` (`measure`/`indicator_measure`).
"""
from __future__ import annotations

from app.planning.queries import select_measure_columns

_MEASURES = [
    {"code": "mass_g", "name": "Масса, г", "unit": "грамм", "is_additive": True, "is_active": True},
    {"code": "revenue", "name": "Выручка", "unit": "рубль", "is_additive": True, "is_active": True},
    {"code": "margin", "name": "Маржа", "unit": "рубль", "is_additive": True, "is_active": True},
    {
        "code": "turnover_months",
        "name": "Оборачиваемость, мес",
        "unit": "месяц",
        "is_additive": False,
        "is_active": True,
    },
]

_INDICATOR_MEASURES = [
    {"indicator_code": "План выпуска", "measure_codes": ["mass_g"]},
    {"indicator_code": "План остатков", "measure_codes": ["mass_g"]},
    {"indicator_code": "План оборачиваемости", "measure_codes": ["turnover_months"]},
    {"indicator_code": "План продаж", "measure_codes": ["mass_g", "revenue", "margin"]},
]


def test_single_indicator_returns_only_its_declared_measures() -> None:
    result = select_measure_columns(_MEASURES, _INDICATOR_MEASURES, ["План продаж"])
    assert [m["code"] for m in result] == ["mass_g", "revenue", "margin"]


def test_single_indicator_with_one_measure_returns_one_column() -> None:
    result = select_measure_columns(_MEASURES, _INDICATOR_MEASURES, ["План оборачиваемости"])
    assert [m["code"] for m in result] == ["turnover_months"]


def test_mixed_indicators_return_all_measures_regardless_of_declaration() -> None:
    result = select_measure_columns(_MEASURES, _INDICATOR_MEASURES, ["План выпуска", "План продаж"])
    assert [m["code"] for m in result] == ["mass_g", "revenue", "margin", "turnover_months"]


def test_empty_indicator_set_returns_all_measures() -> None:
    """Вырожденный случай (пустая выборка) — то же поведение, что «больше одного» (INV, R4)."""
    result = select_measure_columns(_MEASURES, _INDICATOR_MEASURES, [])
    assert [m["code"] for m in result] == ["mass_g", "revenue", "margin", "turnover_months"]


def test_result_order_follows_measures_input_not_indicator_measure_order() -> None:
    """INV-2: порядок результата — по `measure_rows`, даже если `measure_codes` перечислены иначе."""
    shuffled_declaration = [
        {"indicator_code": "План продаж", "measure_codes": ["margin", "mass_g", "revenue"]}
    ]
    result = select_measure_columns(_MEASURES, shuffled_declaration, ["План продаж"])
    assert [m["code"] for m in result] == ["mass_g", "revenue", "margin"]


def test_column_composition_follows_swapped_declaration_not_indicator_name() -> None:
    """Readiness-критерий 6 / INV-1: подмена ОБЪЯВЛЕНИЯ меняет состав столбцов, а не проверка
    имени показателя. Гипотетически «План остатков» дополнительно объявляет `revenue` — функция
    обязана вернуть эту меру для него, хотя в реальной БД такого объявления сегодня нет.
    """
    swapped_declaration = [
        {"indicator_code": "План остатков", "measure_codes": ["mass_g", "revenue"]},
    ]
    result = select_measure_columns(_MEASURES, swapped_declaration, ["План остатков"])
    assert [m["code"] for m in result] == ["mass_g", "revenue"]


def test_indicator_declared_without_any_measure_returns_empty_columns() -> None:
    """INV-4: показатель без единой объявленной меры → пустой список, НЕ все четыре по умолчанию."""
    declaration_without_measures = [{"indicator_code": "План выпуска", "measure_codes": []}]
    result = select_measure_columns(_MEASURES, declaration_without_measures, ["План выпуска"])
    assert result == []


def test_unknown_indicator_not_in_declaration_returns_empty_columns() -> None:
    """Показатель отсутствует в снимке `indicator_measure` вовсе — тот же результат, что «объявлен
    без единой меры» (нет объявления = не разрешено ничего, не «разрешено всё»)."""
    result = select_measure_columns(_MEASURES, [], ["Неизвестный показатель"])
    assert result == []

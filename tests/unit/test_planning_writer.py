"""Формирование нагрузки на запись (F4) — golden-master и трансляция измерений.

specs/003-zapis-plana-v-registr/spec.md: FR-006…FR-009 (трансляция), FR-019 (пустой файл),
FR-020 (`as_of`), FR-021 (golden-master). Без БД и без HTTP: `build_write_payload` — чистая
функция, поэтому эталон детерминирован (в него не попадают автоинкремент и время СУБД).
"""
from __future__ import annotations

import json
from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from app.planning.layouts import MASS_MAX
from app.planning.measures import DEFAULT_CONTRACT_TYPE
from app.planning.models import BatchMeta, PlanOutputRow
from app.planning.parser import parse_plan_output
from app.planning.writer import (
    STATUS_SUCCEEDED,
    DimensionIndex,
    LoadRejectedError,
    build_analytic_group_index,
    build_write_payload,
    payload_to_jsonable,
)
from tests.fixtures_planning import (
    DICT_ANALYTIC_GROUPS,
    DICT_CONTRACT_TYPES,
    DICT_DIRECTIONS,
    DICT_INDICATOR_MEASURES,
    DICT_INDICATORS,
    DICT_PLAN_KINDS,
    annual_fixture_aggregates_only_cells,
    annual_fixture_canon_cells,
    annual_fixture_case_mismatch_group_cells,
    annual_fixture_unknown_direction_cells,
    annual_fixture_unknown_group_cells,
    flat_output_annual_fixture_cells,
    flat_output_annual_fixture_fineness_exceeds_mass_cells,
    flat_output_annual_fixture_fineness_without_mass_cells,
    flat_output_operational_fixture_cells,
    operational_fixture_cells,
    with_basis_label,
    workbook_bytes,
)

#: Тесты этого файла, которые проверяют ОБЩУЮ механику записи (трансляция измерений, диапазоны,
#: аудит), а не форму «Плана выпуска» конкретно, идут через «План остатков» — блочный показатель
#: с одной мерой, не задетый F11.1 (specs/014-mass-fine-measure). Канон-фикстуры
#: (`annual_fixture_canon_cells` и её варианты) остаются БЛОЧНЫМИ без изменений — координаты их
#: мутаций (например, `cells["D4"]`) рассчитаны на блочную форму.
_OSTATKI = "План остатков"

GOLDEN_DIR = Path(__file__).resolve().parents[1] / "golden"

def _measures_by_indicator(
    declared: tuple[tuple[str, str], ...] = DICT_INDICATOR_MEASURES,
) -> dict[str, frozenset[str]]:
    """Объявление «показатель → меры» в форме снимка `DimensionIndex` (как его читает writer)."""
    grouped: dict[str, set[str]] = {}
    for indicator, measure in declared:
        grouped.setdefault(indicator, set()).add(measure)
    return {indicator: frozenset(codes) for indicator, codes in grouped.items()}


DIMENSIONS = DimensionIndex(
    analytic_group=build_analytic_group_index(DICT_ANALYTIC_GROUPS),
    indicators=frozenset(code for code, _ in DICT_INDICATORS),
    plan_kinds=frozenset(code for code, _ in DICT_PLAN_KINDS),
    directions=frozenset(code for code, _ in DICT_DIRECTIONS),
    contract_types=frozenset(code for code, _ in DICT_CONTRACT_TYPES),
    measures_by_indicator=_measures_by_indicator(),
)

LOADED_BY = "analyst@karatov.co"


def _payload(
    cells: dict[str, object],
    *,
    plan_kind: str,
    source_file: str,
    indicator: str = "План выпуска",
    **kwargs,
):
    rows, meta = parse_plan_output(
        workbook_bytes(cells),
        plan_kind=plan_kind,
        year=2026,
        source_file=source_file,
        indicator=indicator,
    )
    return build_write_payload(
        rows, meta, loaded_by=LOADED_BY, dimensions=DIMENSIONS, **kwargs
    )


def _golden(name: str) -> dict:
    return json.loads((GOLDEN_DIR / name).read_text(encoding="utf-8"))

# --- golden-master (FR-021, принцип III) ------------------------------------


def test_write_payload_annual_matches_golden() -> None:
    """Годовая плоская раскладка «Плана выпуска» (F11.1): эталон нагрузки на запись меняться
    молча не должен — включая новую меру `mass_fine_g`."""
    payload = _payload(
        flat_output_annual_fixture_cells(),
        plan_kind="Годовой",
        source_file="ФинПланГод26.xlsx",
    )
    assert payload_to_jsonable(payload) == _golden("write_payload_annual.json")


def test_write_payload_operational_matches_golden() -> None:
    """Оперативная плоская раскладка «Плана выпуска» (F11.1): направление-сентинел «Итого»,
    `as_of` из метки «На ДД.ММ», новая мера `mass_fine_g` на части строк."""
    payload = _payload(
        flat_output_operational_fixture_cells(),
        plan_kind="Оперативный",
        source_file="ФинПланОпер_21.07.xlsx",
    )
    assert payload_to_jsonable(payload) == _golden("write_payload_operational.json")


# --- F18: метка батча-основы в batch-dict (REQ-4) -----------------------------


def test_write_payload_carries_capture_id_from_label() -> None:
    """Файл со служебной строкой «Батч-основа: N»: метка проходит разбор -> `BatchMeta` ->
    batch-dict (пишется в `load_batch.capture_id`). Golden выше проверяет NULL-ветку."""
    rows, meta = parse_plan_output(
        workbook_bytes(with_basis_label(flat_output_annual_fixture_cells(), capture_id=42)),
        plan_kind="Годовой",
        year=2026,
        source_file="ФинПланГод26.xlsx",
    )
    payload = build_write_payload(rows, meta, loaded_by=LOADED_BY, dimensions=DIMENSIONS)
    assert payload.batch["capture_id"] == 42
    # и ничего другого в нагрузке не меняется — тот же эталон, что и без метки
    jsonable = payload_to_jsonable(payload)
    jsonable["batch"]["capture_id"] = None
    assert jsonable == _golden("write_payload_annual.json")


# --- трансляция «имя → код» (FR-006…FR-009) ---------------------------------


def test_analytic_group_translated_to_mirror_code() -> None:
    """В регистр идёт КОД зеркала (NVARCHAR(5)), а не метка из Excel (блокер F4 №1)."""
    payload = _payload(
        annual_fixture_canon_cells(),
        plan_kind="Годовой",
        source_file="f.xlsx",
        indicator=_OSTATKI,
    )
    codes = {fact["analytic_group_code"] for fact in payload.facts}
    assert codes == {"00001", "00003", "00005"}
    assert all(len(code) == 5 for code in codes)


def test_unknown_analytic_group_rejects_whole_load() -> None:
    """Несопоставленная метка → отказ всей загрузки, без тихого пропуска строки."""
    with pytest.raises(LoadRejectedError) as exc:
        _payload(
            annual_fixture_unknown_group_cells(),
            plan_kind="Годовой",
            source_file="f.xlsx",
            indicator=_OSTATKI,
        )
    assert "Обручальные кольца" in str(exc.value)


def test_all_unmapped_labels_listed_at_once() -> None:
    """В сообщении — ВСЕ несопоставленные метки: чинить источник по одной невыносимо."""
    cells = annual_fixture_unknown_group_cells()
    cells["A13"] = "Полный неизвестняк"
    with pytest.raises(LoadRejectedError) as exc:
        _payload(cells, plan_kind="Годовой", source_file="f.xlsx", indicator=_OSTATKI)
    message = str(exc.value)
    assert "Обручальные кольца" in message
    assert "Полный неизвестняк" in message


def test_case_mismatch_is_not_a_match() -> None:
    """«Серебро акция» ≠ «Серебро Акция»: сверка регистра символов — в приложении (Q1).

    Именно этот тест ломался бы, если бы сопоставление делал MS SQL с CI-collation: там метки
    совпали бы, и поведение прода разошлось бы с тестами.
    """
    with pytest.raises(LoadRejectedError) as exc:
        _payload(
            annual_fixture_case_mismatch_group_cells(),
            plan_kind="Годовой",
            source_file="f.xlsx",
            indicator=_OSTATKI,
        )
    assert "Серебро акция" in str(exc.value)


def test_duplicate_names_in_mirror_reject_translation() -> None:
    """Дубль имени в справочнике: трансляция перестала быть функцией → отказ, а не «первое»."""
    with pytest.raises(LoadRejectedError) as exc:
        build_analytic_group_index(
            (("00005", "Цепи"), ("00011", "Цепи")),
        )
    assert "00005" in str(exc.value)
    assert "00011" in str(exc.value)


# --- прочие измерения и ресурс проверяются ДО обращения к БД (FR-010, FR-024) -----


def test_unknown_direction_rejected_by_application() -> None:
    """Направление вне справочника отклоняет приложение, а не FK.

    Опора на FK давала бы понятное сообщение лишь случайно, а метку длиннее NVARCHAR(50)
    MS SQL встретил бы `DataError` (не `IntegrityError`) — то есть 500 вместо 400.
    """
    with pytest.raises(LoadRejectedError) as exc:
        _payload(
            annual_fixture_unknown_direction_cells(),
            plan_kind="Годовой",
            source_file="f.xlsx",
            indicator=_OSTATKI,
        )
    message = str(exc.value)
    assert "Направления не найдены в справочнике" in message
    assert "ОСП заявки" in message


def test_overlong_direction_label_rejected_not_truncated() -> None:
    """Метка длиннее колонки NVARCHAR(50) — отказ приложения, а не усечение/`DataError`."""
    cells = annual_fixture_canon_cells()
    cells["A3"] = "ВЭД " + "очень длинное уточнение направления " * 3  # > 50 символов
    with pytest.raises(LoadRejectedError, match="Направления не найдены в справочнике"):
        _payload(cells, plan_kind="Годовой", source_file="f.xlsx", indicator=_OSTATKI)


def test_negative_mass_rejected() -> None:
    """INV-2 контракта регистра: `mass_g >= 0`. Ни парсер, ни схема этого не ловят."""
    cells = annual_fixture_canon_cells()
    cells["D4"] = -100
    with pytest.raises(LoadRejectedError) as exc:
        _payload(cells, plan_kind="Годовой", source_file="f.xlsx", indicator=_OSTATKI)
    message = str(exc.value)
    assert "Масса вне допустимого диапазона" in message
    assert "ВЭД / Бриллианты / 2026-01" in message  # координата в терминах измерений


def test_mass_beyond_column_range_rejected() -> None:
    """Значение больше DECIMAL(18,2) на MS SQL дало бы `DataError` → 500. Ловим до записи.

    Через файл сюда уже не попасть — величину сверх `MASS_MAX` отсекает парсер (там есть
    координаты ячейки, сообщение полезнее). Строку собираем руками: проверка записи —
    страховка на случай, если payload придёт не из парсера (F6, автозагрузка).
    """
    rows = [
        PlanOutputRow(
            period=date(2026, 1, 1),
            indicator_code="План выпуска",
            plan_kind_code="Годовой",
            direction_code="ВЭД",
            analytic_group_code="Бриллианты",
            mass_g=MASS_MAX + Decimal("0.01"),
        )
    ]
    meta = BatchMeta(
        param_year=2026, param_plan_kind="Годовой", source_file="f.xlsx", row_count=1
    )
    with pytest.raises(LoadRejectedError, match="Масса вне допустимого диапазона"):
        build_write_payload(rows, meta, loaded_by=LOADED_BY, dimensions=DIMENSIONS)


def test_zero_mass_is_allowed() -> None:
    """Явно указанный ноль — значение, а не отсутствие строки (граница INV-2)."""
    cells = annual_fixture_canon_cells()
    cells["D4"] = 0
    payload = _payload(cells, plan_kind="Годовой", source_file="f.xlsx", indicator=_OSTATKI)
    assert Decimal("0.00") in [fact["mass_g"] for fact in payload.facts]


def test_all_problem_classes_reported_together() -> None:
    """Неизвестная группа и неизвестное направление в одном файле — одно сообщение на оба."""
    cells = annual_fixture_unknown_direction_cells()
    cells["A5"] = "Обручальные кольца"
    with pytest.raises(LoadRejectedError) as exc:
        _payload(cells, plan_kind="Годовой", source_file="f.xlsx", indicator=_OSTATKI)
    message = str(exc.value)
    assert "Аналитические группы не найдены" in message
    assert "Направления не найдены" in message


# --- поля версии (FR-017, FR-019, FR-020) -----------------------------------


def test_row_count_equals_number_of_facts() -> None:
    """INV-A на уровне payload: row_count журнала == числу строк регистра."""
    payload = _payload(
        annual_fixture_canon_cells(),
        plan_kind="Годовой",
        source_file="f.xlsx",
        indicator=_OSTATKI,
    )
    assert payload.batch["row_count"] == len(payload.facts)
    assert payload.batch["status"] == STATUS_SUCCEEDED
    assert payload.batch["loaded_by"] == LOADED_BY


def test_as_of_parameter_overrides_file_label() -> None:
    """Явный параметр перекрывает «На 21.07» из файла (Clarifications Q4)."""
    payload = _payload(
        operational_fixture_cells(),
        plan_kind="Оперативный",
        source_file="f.xlsx",
        as_of_override=date(2026, 7, 25),
    )
    assert payload.batch["as_of"] == date(2026, 7, 25)


def test_as_of_taken_from_file_when_parameter_absent() -> None:
    payload = _payload(
        operational_fixture_cells(), plan_kind="Оперативный", source_file="f.xlsx"
    )
    assert payload.batch["as_of"] == date(2026, 7, 21)


def test_annual_as_of_is_null_without_parameter() -> None:
    payload = _payload(
        annual_fixture_canon_cells(),
        plan_kind="Годовой",
        source_file="f.xlsx",
        indicator=_OSTATKI,
    )
    assert payload.batch["as_of"] is None


def test_file_without_plan_values_is_rejected() -> None:
    """Только агрегаты → 0 листовых фактов → отказ, а не пустая версия (FR-019)."""
    with pytest.raises(LoadRejectedError) as exc:
        _payload(
            annual_fixture_aggregates_only_cells(),
            plan_kind="Годовой",
            source_file="f.xlsx",
            indicator=_OSTATKI,
        )
    assert "ни одного планового значения" in str(exc.value)


def test_source_file_normalized_to_column_length() -> None:
    """Имя файла обрезается под NVARCHAR(400), пустое — заменяется, а не роняет загрузку."""
    long_name = "и" * 500 + ".xlsx"
    payload = _payload(
        annual_fixture_canon_cells(),
        plan_kind="Годовой",
        source_file=long_name,
        indicator=_OSTATKI,
    )
    assert len(payload.batch["source_file"]) == 400

    payload_empty = _payload(
        annual_fixture_canon_cells(), plan_kind="Годовой", source_file="", indicator=_OSTATKI
    )
    assert payload_empty.batch["source_file"] == "unknown.xlsx"


def test_mass_is_decimal_with_two_decimals() -> None:
    """Ресурс — Decimal с 2 знаками (контракт), а не float: округление уже сделал парсер."""
    payload = _payload(
        annual_fixture_canon_cells(),
        plan_kind="Годовой",
        source_file="f.xlsx",
        indicator=_OSTATKI,
    )
    masses = [fact["mass_g"] for fact in payload.facts]
    assert all(isinstance(mass, Decimal) for mass in masses)
    assert all(-mass.as_tuple().exponent == 2 for mass in masses)

# ---------------------------------------------------------------------------
# F9.1 — вид договора и объявление мер (specs/010-vid-dogovora-i-mery)
# ---------------------------------------------------------------------------

_BASE_ROW = {
    "period": date(2026, 1, 1),
    "indicator_code": "План выпуска",
    "plan_kind_code": "Годовой",
    "direction_code": "ВЭД",
    # МЕТКА группы из Excel — в код зеркала её переводит writer.
    "analytic_group_code": "Бриллианты",
}

META = BatchMeta(
    param_year=2026,
    param_plan_kind="Годовой",
    source_file="f9.xlsx",
    row_count=1,
)


def _build(rows, *, dimensions=None):
    return build_write_payload(
        rows, META, loaded_by=LOADED_BY, dimensions=dimensions or DIMENSIONS
    )


def test_missing_contract_type_gets_the_default() -> None:
    """Раскладка без разреза по виду договора описывает планы под покупателя (решение владельца)."""
    payload = _build([PlanOutputRow(**_BASE_ROW, mass_g=Decimal("10.00"))])

    assert payload.facts[0]["contract_type_code"] == DEFAULT_CONTRACT_TYPE
    assert payload.defaults_applied == 1


def test_explicit_contract_type_is_kept_and_not_counted_as_default() -> None:
    payload = _build(
        [
            PlanOutputRow(
                **_BASE_ROW, mass_g=Decimal("10.00"), contract_type_code="С давальцем"
            )
        ]
    )

    assert payload.facts[0]["contract_type_code"] == "С давальцем"
    assert payload.defaults_applied == 0


def test_unknown_contract_type_is_rejected_like_any_dimension() -> None:
    """reject-don't-map распространяется на шестое измерение — без исключений."""
    rows = [
        PlanOutputRow(**_BASE_ROW, mass_g=Decimal("10.00"), contract_type_code="С кем-то")
    ]

    with pytest.raises(LoadRejectedError, match="Виды договора не найдены в справочнике"):
        _build(rows)


def test_two_rows_differing_only_by_contract_type_are_two_facts() -> None:
    """Разрез не теряется: две строки, а не одна и не отказ по дублю."""
    payload = _build(
        [
            PlanOutputRow(
                **_BASE_ROW, mass_g=Decimal("10.00"), contract_type_code="С давальцем"
            ),
            PlanOutputRow(
                **_BASE_ROW, mass_g=Decimal("20.00"), contract_type_code="С покупателем"
            ),
        ]
    )

    assert [fact["contract_type_code"] for fact in payload.facts] == [
        "С давальцем",
        "С покупателем",
    ]
    assert payload.batch["row_count"] == 2


@pytest.mark.parametrize(
    ("indicator", "values"),
    [
        ("План выпуска", {"mass_g": Decimal("10.00")}),
        ("План остатков", {"mass_g": Decimal("10.00")}),
        ("План оборачиваемости", {"turnover_months": Decimal("0.50")}),
        (
            "План продаж",
            {
                "mass_g": Decimal("10.00"),
                "revenue": Decimal("100.00"),
                "margin": Decimal("26.40"),
            },
        ),
    ],
)
def test_declared_measures_are_accepted(indicator: str, values: dict) -> None:
    """Каждый показатель со СВОИМИ мерами проходит запись."""
    row = PlanOutputRow(**{**_BASE_ROW, "indicator_code": indicator}, **values)
    payload = _build([row])

    fact = payload.facts[0]
    assert {code: fact[code] for code in values} == values
    # Меры, не объявленные для показателя, ОТСУТСТВУЮТ, а не равны нулю.
    for code in ("mass_g", "revenue", "margin", "turnover_months"):
        if code not in values:
            assert fact[code] is None


@pytest.mark.parametrize(
    ("indicator", "values", "expected"),
    [
        (
            "План остатков",
            {"mass_g": Decimal("10.00"), "revenue": Decimal("100.00")},
            "не несёт меры «Выручка»",
        ),
        (
            "План оборачиваемости",
            {"mass_g": Decimal("10.00"), "turnover_months": Decimal("0.50")},
            "не несёт меры «Масса»",
        ),
        (
            "План выпуска",
            {"turnover_months": Decimal("0.50")},
            "не несёт меры «Оборачиваемость»",
        ),
        (
            # Многомерный показатель с ЧУЖОЙ мерой при том, что свои меры на месте (F9.2
            # ослабление INV-5 касается только «недостающей» претензии — «лишняя» не изменилась).
            "План продаж",
            {
                "mass_g": Decimal("10.00"),
                "revenue": Decimal("100.00"),
                "margin": Decimal("5.00"),
                "turnover_months": Decimal("0.50"),
            },
            "не несёт меры «Оборачиваемость»",
        ),
        (
            # Недостающая мера у второго показателя с массой: правило одно для всех, но
            # проверяется на обоих показателях, а не на одном «представителе».
            "План остатков",
            {"turnover_months": Decimal("0.50")},
            "не несёт ни одной из объявленных ему мер",
        ),
    ],
)
def test_measure_not_declared_for_indicator_is_rejected(
    indicator: str, values: dict, expected: str
) -> None:
    """INV-5: строка несёт РОВНО свои меры — лишняя и недостающая равно отклоняются.

    Дефект молчит по-разному: лишняя мера отдаёт потребителю число, которого у показателя не
    бывает; недостающая — `NULL` там, где потребитель ждёт значение.
    """
    row = PlanOutputRow(**{**_BASE_ROW, "indicator_code": indicator}, **values)

    with pytest.raises(LoadRejectedError) as excinfo:
        _build([row])
    assert expected in str(excinfo.value)
    assert "Загрузка отклонена целиком" in str(excinfo.value)


def test_row_without_any_measure_is_rejected() -> None:
    """Строка без мер — не плановый факт (edge case spec)."""
    row = PlanOutputRow(**_BASE_ROW)

    with pytest.raises(LoadRejectedError, match="не несёт ни одной из объявленных ему мер"):
        _build([row])


@pytest.mark.parametrize(
    "values",
    [
        {"mass_g": Decimal("10.00"), "margin": Decimal("26.40")},  # без выручки
        {"mass_g": Decimal("10.00")},  # только масса
        {"revenue": Decimal("100.00"), "margin": Decimal("26.40")},  # без массы
    ],
)
def test_sales_row_with_partial_measures_is_accepted(values: dict) -> None:
    """F9.2 (ослабление INV-5, эскалация владельцу): «План продаж» объявляет три меры, но строка
    источника несёт ХОТЯ БЫ ОДНУ из них — не обязательно все. Пустая ячейка меры на плоской
    раскладке продаж — валидные данные (FR-009 specs/011/spec.md), не повод отклонять всю загрузку.
    """
    row = PlanOutputRow(**{**_BASE_ROW, "indicator_code": "План продаж"}, **values)

    payload = _build([row])

    fact = payload.facts[0]
    for code in ("mass_g", "revenue", "margin"):
        assert fact[code] == values.get(code)


def test_sales_row_without_any_measure_is_still_rejected() -> None:
    """Единственный случай, где «недостающая» претензия остаётся: строка «Плана продаж» без
    единой из трёх объявленных мер — не частично заполненный факт, а факт без единого значения.
    """
    row = PlanOutputRow(**{**_BASE_ROW, "indicator_code": "План продаж"})

    with pytest.raises(LoadRejectedError, match="не несёт ни одной из объявленных ему мер"):
        _build([row])


def test_indicator_without_declared_measures_cannot_be_written() -> None:
    """Отсутствие объявления — не «разрешено всё»: иначе нет правила = самое слабое правило."""
    dimensions = replace(
        DIMENSIONS,
        measures_by_indicator=_measures_by_indicator(
            tuple(pair for pair in DICT_INDICATOR_MEASURES if pair[0] != "План выпуска")
        ),
    )
    row = PlanOutputRow(**_BASE_ROW, mass_g=Decimal("10.00"))

    with pytest.raises(LoadRejectedError, match="не объявлено ни одной меры"):
        _build([row], dimensions=dimensions)


def test_negative_margin_is_accepted_and_counted() -> None:
    """F9.2: маржа принимает отрицательные значения — плановый убыток (акция/промо) экономически
    возможен (Clarifications Q3, specs/011-raskladki-po-pokazatelyu/spec.md). Диапазон расширен
    ТОЛЬКО у маржи; факт учитывается для аудита, не отклоняет загрузку (FR-021).
    """
    row = PlanOutputRow(
        **{**_BASE_ROW, "indicator_code": "План продаж"},
        mass_g=Decimal("10.00"),
        revenue=Decimal("100.00"),
        margin=Decimal("-1.00"),
    )

    payload = _build([row])

    assert payload.negative_margin_rows == 1
    assert payload.facts[0]["margin"] == Decimal("-1.00")


def test_negative_mass_is_still_rejected() -> None:
    """Остальные три меры остаются неотрицательными — F9.2 сужает диапазон только маржи."""
    row = PlanOutputRow(**{**_BASE_ROW, "indicator_code": "План выпуска"}, mass_g=Decimal("-5.00"))

    with pytest.raises(LoadRejectedError, match="Масса вне допустимого диапазона"):
        _build([row])


def test_measure_with_three_decimals_is_rejected() -> None:
    """DECIMAL(…,2) округлил бы третий знак МОЛЧА — то есть изменил принятое значение."""
    row = PlanOutputRow(
        **{**_BASE_ROW, "indicator_code": "План оборачиваемости"},
        turnover_months=Decimal("0.505"),
    )

    with pytest.raises(LoadRejectedError, match="более 2 знаков после запятой"):
        _build([row])


def test_all_measure_complaints_are_reported_in_one_message() -> None:
    """Все претензии за одну попытку (FR-015): чинить источник по одной строке — столько
    попыток, сколько дефектов.

    F9.2 ослабила INV-5 для показателей с несколькими мерами (см. `_measure_problems`): частично
    заполненная строка «Плана продаж» больше не «недостающая» претензия (тест на это —
    `test_sales_row_with_partial_measures_is_accepted`). Здесь — два случая, которые ОСТАЮТСЯ
    претензией и после ослабления: показатель с единственной мерой получил чужую (без своей) и
    показатель с несколькими мерами не получил НИ ОДНОЙ.
    """
    rows = [
        PlanOutputRow(
            **{**_BASE_ROW, "indicator_code": "План остатков"},
            revenue=Decimal("100.00"),  # чужая мера, своей (массы) нет вовсе
        ),
        PlanOutputRow(
            **{**_BASE_ROW, "indicator_code": "План продаж", "analytic_group_code": "Цепи"},
            # ни одной из трёх объявленных мер — единственный случай «недостающей» для
            # многомерного показателя после ослабления INV-5
        ),
    ]

    with pytest.raises(LoadRejectedError) as excinfo:
        _build(rows)
    message = str(excinfo.value)
    assert "«Выручка»" in message and "«Маржа»" in message
    assert "План остатков" in message and "План продаж" in message


# ---------------------------------------------------------------------------
# F11.1 — мера «Масса в чистоте»: 0 ≤ mass_fine_g ≤ mass_g (REQ-5, research.md R5/R10)
# ---------------------------------------------------------------------------


def test_fineness_exceeding_mass_rejected_without_partial_write() -> None:
    """`mass_fine_g > mass_g` в одной строке из нескольких — отказ ВСЕГО батча, ноль фактов."""
    with pytest.raises(LoadRejectedError, match="больше массы"):
        _payload(
            flat_output_annual_fixture_fineness_exceeds_mass_cells(),
            plan_kind="Годовой",
            source_file="f.xlsx",
        )


def test_fineness_without_mass_rejected() -> None:
    """`mass_fine_g` заполнена, `mass_g` в той же строке — нет: чистота без массы не определена
    (действующее заключение F11, раздел 10.1)."""
    with pytest.raises(LoadRejectedError, match="без массы"):
        _payload(
            flat_output_annual_fixture_fineness_without_mass_cells(),
            plan_kind="Годовой",
            source_file="f.xlsx",
        )


def test_fineness_equal_to_mass_is_allowed() -> None:
    """Граница `mass_fine_g == mass_g` (проба 999,9) — валидна, не отклоняется."""
    row = PlanOutputRow(
        **{**_BASE_ROW, "indicator_code": "План выпуска"},
        mass_g=Decimal("10.00"),
        mass_fine_g=Decimal("10.00"),
    )
    payload = _build([row])
    assert payload.facts[0]["mass_fine_g"] == Decimal("10.00")


def test_fineness_zero_with_mass_is_allowed() -> None:
    """Граница `mass_fine_g == 0` при заполненной массе — валидное значение (чистого металла в
    сплаве, по данным, нет), отличное от `mass_fine_g == NULL` (структура по пробам не задана,
    раздел 10.5 заключения)."""
    row = PlanOutputRow(
        **{**_BASE_ROW, "indicator_code": "План выпуска"},
        mass_g=Decimal("10.00"),
        mass_fine_g=Decimal("0.00"),
    )
    payload = _build([row])
    assert payload.facts[0]["mass_fine_g"] == Decimal("0.00")


def test_fineness_negative_rejected_by_generic_range_check() -> None:
    """Нижняя граница `mass_fine_g < 0` — отклоняется РОДОВОЙ проверкой диапазона
    (`measures.MEASURE_RANGE[MASS_FINE]`), не `_fineness_problems` (research.md R5: не дублировать
    один дефект двумя сообщениями)."""
    row = PlanOutputRow(
        **{**_BASE_ROW, "indicator_code": "План выпуска"},
        mass_g=Decimal("10.00"),
        mass_fine_g=Decimal("-1.00"),
    )
    with pytest.raises(LoadRejectedError, match="Масса в чистоте вне допустимого диапазона"):
        _build([row])


def test_fineness_not_checked_for_other_indicators() -> None:
    """Показатель, не несущий `mass_fine_g` (не «План выпуска»), не подвергается этой проверке —
    строка отклоняется как «лишняя мера», а не «чистота без массы»/«чистота больше массы»."""
    row = PlanOutputRow(
        **{**_BASE_ROW, "indicator_code": "План остатков"},
        mass_g=Decimal("10.00"),
        mass_fine_g=Decimal("999.00"),
    )
    with pytest.raises(LoadRejectedError) as excinfo:
        _build([row])
    message = str(excinfo.value)
    assert "не несёт меры" in message
    assert "без массы" not in message and "больше массы" not in message

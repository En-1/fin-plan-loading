"""033/REQ-1+REQ-2+REQ-4: направленческий разрез, рабочее значение брака и
итоги за пересечение — сервер.

Общая фикстура `tests/golden/screen_rollup_033_fixture.json` (числа — ручной
расчёт) читается этим тестом (pytest) и фронтовым `rollupParity.test.ts`
(node --test): одна и та же свёртка обязана совпадать поровну — паритет
`compute_rollup` ↔ `computeAll` (бриф 033, «Ограничения»). Ветви REQ-4
(закрытый/as_of/будущий) покрыты и напрямую (`working_brak`), и свёрткой.
«Расчётный выпуск» (REQ-1) и ΣПН за пересечение (REQ-2, Δзаказов) — функциями
модуля (`release_output`/`release_orders`), теми же, что читает роутер.
"""
from __future__ import annotations

import json
import pathlib
from datetime import date
from decimal import Decimal

from app.planning.formulas import (
    DirGroupMonthOperands,
    DirGroupOperands,
    GroupMonthOperands,
    GroupOperands,
    ManualTransfer,
    OrdersMonthOperands,
    OrdersRowOperands,
    ScreenOperands,
    compute_rollup,
    release_orders,
    release_output,
    working_brak,
)

FIXTURE_033 = pathlib.Path(__file__).parent / "golden" / "screen_rollup_033_fixture.json"


def _d(value: str) -> Decimal:
    return Decimal(value)


def _m(value: str) -> date:
    return date.fromisoformat(value)


def _operands_033(fixture: dict) -> ScreenOperands:
    rows = tuple(
        OrdersRowOperands(
            direction=row["direction"],
            group=row["group"],
            months={
                _m(month): OrdersMonthOperands(
                    _d(per["plan_prev"]) if per.get("plan_prev") is not None else None,
                    _d(per["zaya_utv"]) if per.get("zaya_utv") is not None else None,
                    _d(per["ost"]) if per.get("ost") is not None else None,
                )
                for month, per in row["months"].items()
            },
        )
        for row in fixture["rows"]
    )
    groups = tuple(
        GroupOperands(
            group=item["group"],
            months={
                _m(month): GroupMonthOperands(
                    _d(per["zap"]) if per.get("zap") is not None else None,
                    _d(per["brak"]) if per.get("brak") is not None else None,
                )
                for month, per in item["months"].items()
            },
        )
        for item in fixture["groups"]
    )
    dir_groups = tuple(
        DirGroupOperands(
            direction=item["direction"],
            group=item["group"],
            months={
                _m(month): DirGroupMonthOperands(
                    _d(per["zap"]) if per.get("zap") is not None else None,
                    _d(per["brak"]) if per.get("brak") is not None else None,
                )
                for month, per in item["months"].items()
            },
        )
        for item in fixture["dir_groups"]
    )
    transfers = tuple(
        ManualTransfer(
            group=item["group"],
            from_month=_m(item["from"]),
            to_month=item["to"] and _m(item["to"]),
            mass=_d(item["mass"]),
        )
        for item in fixture["transfers"]
    )
    return ScreenOperands(
        months=tuple(_m(m) for m in fixture["months"]),
        rows=rows,
        groups=groups,
        corrections=(),
        transfers=transfers,
        locks=tuple(fixture["locks"]),
        ost_assign=_m(fixture["ost_assign"]),
        dir_groups=dir_groups,
        as_of_month=_m(fixture["as_of_month"]),
        scrap_rates={code: _d(rate) for code, rate in fixture["scrap_rates"].items()},
    )


def test_working_brak_three_branches() -> None:
    """REQ-4 → 038/REQ-3 (П.3): ветви месяца от as_of СЛЕПКА (не от замков):
    закрытый = факт; всякий незакрытый (as_of и будущий) =
    max(факт, фактЗапуск × %). «Будущие = 0» 033/REQ-4 отменено. Слепка нет
    (None) — всё «закрыто»: факт брака не теряется (консервативно)."""
    as_of = date(2026, 12, 1)
    rate = Decimal("0.10")

    # Закрытый (11 < 12): факт, прогноза нет. Факта нет → 0, не None.
    assert working_brak(date(2026, 11, 1), None, None, rate, as_of) == (Decimal("0.00"), None)
    assert working_brak(date(2026, 11, 1), Decimal("60.000"), Decimal("1.000"), rate, as_of) == (
        Decimal("1.00"),
        None,
    )

    # Месяц as_of: прогноз = фактЗапуск × %; рабочее = max(факт, прогноз).
    # Прогноз больше — берётся прогноз (план брака перекрывает факт).
    assert working_brak(date(2026, 12, 1), Decimal("50.000"), Decimal("2.000"), rate, as_of) == (
        Decimal("5.00"),
        Decimal("5.00"),
    )
    # Факт больше — рабочее = факт.
    assert working_brak(date(2026, 12, 1), Decimal("10.000"), Decimal("6.000"), rate, as_of) == (
        Decimal("6.00"),
        Decimal("1.00"),
    )
    # Ставки нет (0%): прогноз 0, рабочее = факт.
    assert working_brak(date(2026, 12, 1), Decimal("40.000"), Decimal("1.000"), Decimal(0), as_of) == (
        Decimal("1.00"),
        Decimal("0.00"),
    )
    # Запуска нет: прогноза нет (нет фактЗапуска); факт решает.
    assert working_brak(date(2026, 12, 1), None, Decimal("3.000"), rate, as_of) == (
        Decimal("3.00"),
        None,
    )

    # Будущий (2027-01 > 2026-12) — то же правило, что месяц as_of (038/П.3):
    # прогноз 99 × 10% = 9.90 > факт 9 → рабочее 9.90, прогноз показывается.
    assert working_brak(date(2027, 1, 1), Decimal("99.000"), Decimal("9.000"), rate, as_of) == (
        Decimal("9.90"),
        Decimal("9.90"),
    )
    # Будущий, факт больше прогноза: рабочее = факт, прогноз — в тултипе.
    assert working_brak(date(2027, 2, 1), Decimal("50.000"), Decimal("9.000"), rate, as_of) == (
        Decimal("9.00"),
        Decimal("5.00"),
    )
    # Будущий, ставки нет (запись справочника отсутствует = 0%): факт.
    assert working_brak(date(2027, 3, 1), Decimal("99.000"), Decimal("7.000"), Decimal(0), as_of) == (
        Decimal("7.00"),
        Decimal("0.00"),
    )
    # Будущий без запуска и без факта: 0, прогноза нет.
    assert working_brak(date(2027, 4, 1), None, None, rate, as_of) == (Decimal("0.00"), None)

    # Слепка нет (None — фикстуры/старые сценарии): всё «закрыто» → факт.
    assert working_brak(date(2027, 1, 1), Decimal("99.000"), Decimal("9.000"), rate, None) == (
        Decimal("9.00"),
        None,
    )


def test_working_brak_forecast_rounding_parity() -> None:
    """REQ-4/REQ-8, must_fix review 033 к.2: округление прогноза — ОДИНОЧНОЕ
    ``floor(x*100 + 0.5)/100`` от точного произведения Decimal. Это эталон для
    фронта (``workingBrak``, ``formulas.ts``): там ``r2`` через масштаб 1e-3
    давал двойное округление — 1.249 × 0.1 → 0.13 вместо 0.12, 12.349 × 0.1 →
    1.24 вместо 1.23 (экран ≠ запись на 0.01 г). Те же пары — в
    ``rollupParity33.test.ts``; границы 1.249/12.349 — и в общей фикстуре 033
    (пары «ТестОкр1»/«ТестОкр2» в dir_calc)."""
    as_of = date(2026, 12, 1)
    cases = [
        ("1.249", "0.1000", "0.12"),  # окно x.xx45…x.xx4999: вниз, не вверх
        ("12.349", "0.1000", "1.23"),
        ("200.000", "0.1500", "30.00"),  # круглая пара (замер verify к.1/к.2)
        ("30.000", "0.1000", "3.00"),
        ("100.000", "0.1235", "12.35"),  # ставка 4 знака, половинка — вверх
        ("1000.001", "0.0300", "30.00"),  # 3-й–5-й знаки произведения отбрасываются
    ]
    for zap, rate, expected in cases:
        assert working_brak(as_of, _d(zap), Decimal(0), _d(rate), as_of) == (
            _d(expected),
            _d(expected),
        ), (zap, rate)
    # Запуска нет (None) — прогноза нет (038/П.3: прогноз = фактЗапуск × %АГ;
    # без фактЗапуска показывать нечего), факт решает.
    assert working_brak(as_of, None, Decimal(0), _d("0.10"), as_of) == (
        Decimal("0.00"),
        None,
    )
    # Будущий месяц — та же арифметика одиночного округления (038/П.3).
    future = date(2027, 1, 1)
    assert working_brak(future, _d("1.249"), Decimal(0), _d("0.1000"), as_of) == (
        Decimal("0.12"),
        Decimal("0.12"),
    )
    assert working_brak(future, _d("100.000"), _d("3.000"), _d("0.1235"), as_of) == (
        Decimal("12.35"),
        Decimal("12.35"),
    )


def test_server_rollup_033_fixture() -> None:
    fixture = json.loads(FIXTURE_033.read_text(encoding="utf-8"))
    rollup = compute_rollup(_operands_033(fixture))
    months = [ _m(m) for m in fixture["months"] ]

    # Строки заказов: влитие недобора M0 → M1 и закрытые месяцы (регресс 027).
    for expected_row in fixture["expected"]["rows"]:
        per = rollup.row_calc[(expected_row["direction"], expected_row["group"])]
        for calc, expected in zip(per, expected_row["months"], strict=True):
            assert calc.ez == _d(expected["ez"])
            assert calc.pn == _d(expected["pn"])

    # Группы: ПВ по РАБОЧЕМУ браку; brak — рабочее, brak_fact/brak_forecast —
    # состав тултипа «факт X · прогноз Y» (прогноз — только в месяце as_of).
    for expected_group in fixture["expected"]["groups"]:
        per = rollup.group_calc[expected_group["group"]]
        for calc, expected in zip(per, expected_group["months"], strict=True):
            assert calc.pv == _d(expected["pv"]), expected_group["group"]
            assert calc.brak == _d(expected["brak"])
            assert calc.brak_fact == (
                _d(expected["brak_fact"]) if expected["brak_fact"] is not None else None
            )
            assert calc.brak_forecast == (
                _d(expected["brak_forecast"]) if expected["brak_forecast"] is not None else None
            )
            assert calc.ost_in == _d(expected["ost_in"])
            assert calc.ost_total == (
                _d(expected["ost_total"]) if expected["ost_total"] is not None else None
            )
            assert calc.tr == _d(expected["tr"])

    # REQ-1: направленческий разрез — суммы пар (направление × группа) и строк
    # заказов направления; брак пар — рабочее значение (квантуется по парам).
    for expected_dir in fixture["expected"]["dir_calc"]:
        per = rollup.dir_calc[expected_dir["direction"]]
        for calc, expected in zip(per, expected_dir["months"], strict=True):
            assert calc.zap == (
                _d(expected["zap"]) if expected["zap"] is not None else None
            ), expected_dir["direction"]
            assert calc.brak == _d(expected["brak"])
            assert calc.brak_fact == (
                _d(expected["brak_fact"]) if expected["brak_fact"] is not None else None
            )
            assert calc.brak_forecast == (
                _d(expected["brak_forecast"]) if expected["brak_forecast"] is not None else None
            )
            assert calc.ost == (
                _d(expected["ost"]) if expected["ost"] is not None else None
            )
            assert calc.ez == _d(expected["ez"])

    # «Расчётный выпуск» за пересечение: (ΣЗапуск − ΣБрак_раб) + Остатки +
    # ΣЕщеЗаяв по месяцам базиса, БЕЗ переносов — ФУНКЦИЯ модуля (release_output,
    # REQ-1): та же арифметика, что читает роутер для П.1; направление без
    # строк — в dir_calc есть (ez из строк), в release — своя строка.
    basis_months = {_m(m) for m in fixture["basis_months"]}
    for expected in fixture["expected"]["release"]:
        per = rollup.dir_calc[expected["direction"]]
        assert release_output(per, tuple(months), basis_months) == _d(
            expected["value"]
        ), expected["direction"]
    # Пересечения нет (базис пуст) — None («—»), не 0; направления в разрезе
    # нет — 0 при непустом базисе (сумма пустого множества).
    assert release_output(rollup.dir_calc["ВЭД"], tuple(months), frozenset()) is None
    assert release_output(None, tuple(months), basis_months) == Decimal(0)

    # REQ-2: Σ ПланНовый строк направления за то же пересечение (Δзаказов,
    # release_orders) — функции роутера блока basis_repro; направление без
    # строк (Выставка — только пары) — 0.
    for expected in fixture["expected"]["release_orders"]:
        value = release_orders(
            rollup.row_calc, expected["direction"], tuple(months), basis_months
        )
        assert value == _d(expected["value"]), expected["direction"]
    # Пустой разрез (строк нет вообще) — 0: Δзаказов честен без «—».
    assert release_orders({}, "ВЭД", tuple(months), basis_months) == Decimal(0)

    for calc, expected in zip(
        rollup.balances, fixture["expected"]["balances"], strict=True
    ):
        assert calc.month == _m(expected["month"])
        assert calc.b1 == _d(expected["b1"])
        assert calc.b2 == _d(expected["b2"])
        if expected["d1"] is None:
            assert calc.d1 is None and calc.d2 is None and calc.div is None
        else:
            assert calc.d1 == _d(expected["d1"])
            assert calc.d2 == _d(expected["d2"])
            assert calc.div == _d(expected["div"])

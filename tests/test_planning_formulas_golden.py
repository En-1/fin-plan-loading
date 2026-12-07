"""Паритет серверной свёртки витрины с фронтовым предпросмотром (REQ-8, окно 027).

Запись версии из экрана считает итог СЕРВЕРОМ (`app.planning.formulas`), но
записанное обязано совпадать с предпросмотром витрины, который считает ФРОНТ
(`web/src/plan/formulas.ts`, `computeAll`). Обе стороны — порт одной формулы ФД
§4, и расхождение портов ловится только ОБЩЕЙ фикстурой: один и тот же набор
операндов + одни и те же ожидания читают этот тест (Python) и
`web/src/plan/rollupParity.test.ts` (node --test). Эталон —
`tests/golden/screen_rollup_fixture.json` (числа — ручной расчёт мира
`test_plan_versions.world`).
"""
from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from pathlib import Path

from app.planning.formulas import (
    GroupMonthOperands,
    GroupOperands,
    ManualCorrection,
    ManualTransfer,
    OrdersMonthOperands,
    OrdersRowOperands,
    ScreenOperands,
    compute_rollup,
    r2,
)

FIXTURE = Path(__file__).parent / "golden" / "screen_rollup_fixture.json"
R2_PROBES = Path(__file__).parent / "golden" / "r2_half_probes.json"


def _decimal(value: str) -> Decimal:
    return Decimal(value)


def _month(value: str) -> date:
    return date.fromisoformat(value)


def _operands(fixture: dict) -> ScreenOperands:
    rows = tuple(
        OrdersRowOperands(
            direction=row["direction"],
            group=row["group"],
            months={
                _month(month): OrdersMonthOperands(
                    _decimal(per["plan_prev"]) if per.get("plan_prev") is not None else None,
                    _decimal(per["zaya_utv"]) if per.get("zaya_utv") is not None else None,
                    _decimal(per["ost"]) if per.get("ost") is not None else None,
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
                _month(month): GroupMonthOperands(
                    _decimal(per["zap"]) if per.get("zap") is not None else None,
                    _decimal(per["brak"]) if per.get("brak") is not None else None,
                )
                for month, per in item["months"].items()
            },
        )
        for item in fixture["groups"]
    )
    corrections = tuple(
        ManualCorrection(
            direction=item["direction"],
            group=item["group"],
            month=_month(item["month"]),
            value=_decimal(item["value"]),
        )
        for item in fixture["corrections"]
    )
    transfers = tuple(
        ManualTransfer(
            group=item["group"],
            from_month=_month(item["from"]),
            to_month=item["to"] and _month(item["to"]),
            mass=_decimal(item["mass"]),
        )
        for item in fixture["transfers"]
    )
    return ScreenOperands(
        months=tuple(_month(m) for m in fixture["months"]),
        rows=rows,
        groups=groups,
        corrections=corrections,
        transfers=transfers,
        locks=tuple(fixture["locks"]),
        ost_assign=_month(fixture["ost_assign"]),
    )


def test_server_rollup_matches_shared_fixture() -> None:
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    rollup = compute_rollup(_operands(fixture))

    for expected_row in fixture["expected"]["rows"]:
        per = rollup.row_calc[(expected_row["direction"], expected_row["group"])]
        for calc, expected in zip(per, expected_row["months"], strict=True):
            assert calc.ez == _decimal(expected["ez"])
            assert calc.pn == _decimal(expected["pn"])

    for expected_group in fixture["expected"]["groups"]:
        per = rollup.group_calc[expected_group["group"]]
        for calc, expected in zip(per, expected_group["months"], strict=True):
            assert calc.ez == _decimal(expected["ez"])
            assert calc.pn == _decimal(expected["pn"])
            assert calc.pv == _decimal(expected["pv"])

    for calc, expected in zip(
        rollup.balances, fixture["expected"]["balances"], strict=True
    ):
        assert calc.month == _month(expected["month"])
        assert calc.b1 == _decimal(expected["b1"])
        assert calc.b2 == _decimal(expected["b2"])
        # Первый месяц окна: Δ нет («не считалось», NULL), не ноль («совпало»).
        if expected["d1"] is None:
            assert calc.d1 is None and calc.d2 is None and calc.div is None
        else:
            assert calc.d1 == _decimal(expected["d1"])
            assert calc.d2 == _decimal(expected["d2"])
            assert calc.div == _decimal(expected["div"])


def test_r2_half_probes_parity() -> None:
    """030/П.7 (backlog 230): пробы половинок x.xx5 — сервер-эталон на общей фикстуре.

    Общий файл с фронтовым тестом (`web/src/plan/rollupParity.test.ts`): все 10
    проб обязаны совпадать сервер/фронт — половинки округляются half-up (exact),
    без float-шума (записанная версия = предпросмотр, REQ-8).
    """
    probes = json.loads(R2_PROBES.read_text(encoding="utf-8"))["probes"]
    assert len(probes) == 10, "в фикстуре обязано быть 10 проб"
    for probe in probes:
        assert r2(_decimal(probe["mass"])) == _decimal(probe["expected"]), probe["mass"]

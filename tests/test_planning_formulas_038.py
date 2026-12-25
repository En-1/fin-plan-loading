"""038/REQ-1…REQ-4: блок «Выпуск» по группам, золотой итог, окно репро — сервер.

Общая фикстура `tests/golden/screen_release_038_seti_fixture.json` — sanitized-
снимок «Сетей» по числам диагностики 033 §E (слепок экрана 66, слепок записи 63,
«План прошлый» батча 26, корректировки версии 35). Её читают этот тест (pytest)
и фронтовый `rollupParity38.test.ts` (node --test): сервер `formulas.py` и фронт
`formulas.ts` обязаны совпасть поровну — паритет.

Что фиксирует:
  * REQ-1 (П.1) — разрез пар «направление × группа», Σ золотых пар = итогу
    направления;
  * REQ-2 (П.2) — итог направления только по золоту (серебро — справочно);
  * REQ-4 (П.4) — окно воспроизведения каноническое: Δзак в окне без первого
    месяца та же, что в полном (в §E было 535,95 против 298,84).

Бриф: docs/task-specs/038-acceptance-wave.task-spec.md (Р.1, Р.2, Р.4-К3).
"""
from __future__ import annotations

import json
import pathlib
from datetime import date
from decimal import Decimal

from app.planning.formulas import (
    DirGroupMonthOperands,
    DirGroupOperands,
    ManualCorrection,
    OrdersMonthOperands,
    OrdersRowOperands,
    ScreenOperands,
    canonical_repro_window,
    compute_rollup,
    direction_totals,
    pair_orders,
    pair_output,
)

FIXTURE = pathlib.Path(__file__).parent / "golden" / "screen_release_038_seti_fixture.json"


def _d(value: str | None) -> Decimal | None:
    return None if value is None else Decimal(value)


def _m(value: str) -> date:
    return date.fromisoformat(value)


def _operands(fixture: dict, side: dict, months: tuple[date, ...]) -> ScreenOperands:
    direction = fixture["direction"]
    rows = tuple(
        OrdersRowOperands(
            direction=direction,
            group=row["group"],
            months={
                _m(month): OrdersMonthOperands(
                    _d(per.get("plan_prev")), _d(per.get("zaya_utv")), _d(per.get("ost"))
                )
                for month, per in row["months"].items()
            },
        )
        for row in side["rows"]
    )
    dir_groups = tuple(
        DirGroupOperands(
            direction=direction,
            group=row["group"],
            months={
                _m(month): DirGroupMonthOperands(_d(per.get("zap")), _d(per.get("brak")))
                for month, per in row["months"].items()
            },
        )
        for row in side["dir_groups"]
    )
    return ScreenOperands(
        months=months,
        rows=rows,
        groups=(),
        corrections=tuple(
            ManualCorrection(
                direction=direction,
                group=item["group"],
                month=_m(item["month"]),
                value=Decimal(item["value"]),
            )
            for item in side["corrections"]
        ),
        locks=tuple(month > _m(fixture["as_of_month"]) for month in months),
        dir_groups=dir_groups,
        as_of_month=_m(fixture["as_of_month"]),
        scrap_rates={code: Decimal(rate) for code, rate in fixture["scrap_rates"].items()},
        gold=frozenset(fixture["gold"]),
    )


def _totals(rollup, fixture: dict, groups: set[str], window: tuple[date, ...], basis: frozenset[date]):
    return direction_totals(
        rollup.pair_calc, rollup.row_calc, groups, fixture["direction"], window, basis
    )


def _q(value: Decimal) -> str:
    return str(value.quantize(Decimal("0.01")))


def test_canonical_repro_window_prepends_from_as_of() -> None:
    """Окно репро — непрерывный ряд от месяца as_of до конца окна пользователя."""
    dec, jan, feb, mar = (
        date(2026, 12, 1), date(2027, 1, 1), date(2027, 2, 1), date(2027, 3, 1)
    )
    # Окно с января: M0 (декабрь) добавляется спереди.
    assert canonical_repro_window((jan, feb, mar), dec) == (dec, jan, feb, mar)
    # Два выпавших месяца и переход года (as_of нояб.26, окно с января).
    assert canonical_repro_window((jan, feb), date(2026, 11, 1)) == (
        date(2026, 11, 1), dec, jan, feb
    )
    # Дефолтное окно (начинается не позже as_of) — как есть: байт-в-байт прежний ответ.
    assert canonical_repro_window((dec, jan, feb), dec) == (dec, jan, feb)
    assert canonical_repro_window((date(2026, 11, 1), dec, jan), dec) == (
        date(2026, 11, 1), dec, jan
    )
    # Слепка нет (синтетика фикстур) — окно не меняется.
    assert canonical_repro_window((jan, feb), None) == (jan, feb)


def test_seti_fixture_screen_pairs_and_gold_total() -> None:
    """REQ-1+REQ-2: строка группы — «Расч. выпуск» пары; Σ золотых пар = итог
    направления; серебро — справочно, в итог не входит. Числа — §E (окна A и B)."""
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    gold = set(fixture["gold"])
    silver = set(fixture["silver"])
    for key in ("A", "B"):
        window = fixture["windows"][key]
        months = tuple(_m(x) for x in window["months"])
        basis = frozenset(_m(x) for x in window["basis_months"])
        rollup = compute_rollup(_operands(fixture, fixture["screen"], months))
        expected = fixture["expected"]["screen"][key]
        assert [_q(v) for v in _totals(rollup, fixture, gold, months, basis)] == expected["gold"], key
        assert [_q(v) for v in _totals(rollup, fixture, silver, months, basis)] == expected["silver"], key
        # Разрез пар: каждая пара — pv/pn фикстуры; Σ золотых пар = итогу.
        pairs = {
            group: [
                _q(pair_output(per, months, basis) or Decimal(0)),
                _q(pair_orders(rollup.row_calc.get((fixture["direction"], group)), months, basis)),
            ]
            for (direction, group), per in rollup.pair_calc.items()
        }
        assert pairs == expected["pairs"], key
        assert set(pairs) == gold | silver, key
        for index in (0, 1):
            assert sum((Decimal(pairs[g][index]) for g in gold), Decimal(0)) == Decimal(
                expected["gold"][index]
            ), (key, index)
            # Итог по всем парам = золото + серебро (серебро — та же формула).
            assert Decimal(expected["gold"][index]) + Decimal(expected["silver"][index]) == Decimal(
                expected["all"][index]
            ), (key, index)


def test_seti_fixture_repro_window_canonical_and_delta_invariant() -> None:
    """REQ-4 (П.4): окно репро каноническое, итоги — по исходному пересечению.
    Δзак «Сетей» в окне B (без декабря) та же, что в полном окне A: 298,84 по
    всем строкам и 200,00 по золоту — декабрьского недобора (535,95 в §E) нет."""
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    gold = set(fixture["gold"])
    silver = set(fixture["silver"])
    as_of = _m(fixture["as_of_month"])
    for key in ("A", "B"):
        window = fixture["windows"][key]
        months = tuple(_m(x) for x in window["months"])
        basis = frozenset(_m(x) for x in window["basis_months"])
        # Воспроизведение: окно — канон от as_of (для B добавляется декабрь),
        # итоги — по пересечению исходного окна.
        repro_window = canonical_repro_window(months, as_of)
        repro = compute_rollup(_operands(fixture, fixture["repro"], repro_window))
        expected_repro = fixture["expected"]["repro"][key]
        for name, groups in (("gold", gold), ("silver", silver), ("all", gold | silver)):
            assert tuple(_q(v) for v in _totals(repro, fixture, groups, repro_window, basis)) == (
                expected_repro[name][0],
                expected_repro[name][1],
            ), (key, name)
        # Δ = текущая сторона − воспроизведение.
        screen = compute_rollup(_operands(fixture, fixture["screen"], months))
        for name, groups in (("gold", gold), ("silver", silver), ("all", gold | silver)):
            left = _totals(screen, fixture, groups, months, basis)
            right = _totals(repro, fixture, groups, repro_window, basis)
            assert (_q(left[0] - right[0]), _q(left[1] - right[1])) == tuple(
                fixture["expected"]["delta"][key][name]
            ), (key, name)
    # Инвариант к началу окна: Δзак одинакова в A и B.
    for name in ("gold", "silver", "all"):
        assert fixture["expected"]["delta"]["A"][name][1] == fixture["expected"]["delta"]["B"][name][1], name
    assert fixture["expected"]["delta"]["A"]["all"][1] == "298.84"
    assert fixture["expected"]["delta"]["A"]["gold"][1] == "200.00"
    assert fixture["expected"]["delta"]["A"]["silver"][1] == "98.84"


def test_seti_fixture_regression_numbers_of_acceptance() -> None:
    """Числа живой приёмки (§E) — чтобы изменение не прошло незамеченным:
    Σ ПланНовый текущей стороны 204 741,30; «Расч. выпуск» 212 587,09 (§E:
    212 673,37 − факт брака января 86,28, П.3); Δвып по всем строкам 3 486,81
    (§E: 3 518,46 — та же поправка брака), по золоту 3 387,97."""
    expected = json.loads(FIXTURE.read_text(encoding="utf-8"))["expected"]
    assert expected["screen"]["A"]["all"] == ["212587.09", "204741.30"]
    assert expected["screen"]["A"]["gold"] == ["212587.09", "204642.46"]
    assert expected["screen"]["A"]["silver"] == ["0.00", "98.84"]
    assert expected["repro"]["A"]["gold"] == ["209199.12", "204442.46"]
    assert expected["delta"]["A"]["all"] == ["3486.81", "298.84"]
    assert expected["delta"]["A"]["gold"] == ["3387.97", "200.00"]

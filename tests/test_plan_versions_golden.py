"""Golden-master нагрузки записи версии плана из экрана (фича 027, REQ-8).

`[Δ]`-путь записи обязан иметь эталон (конституция III, канон
`test_declared_inputs_golden.py`). Предмет — ЧИСТАЯ сборка
`build_plan_version_payload` (+ `payload_to_jsonable`): ровно то, что уйдёт в
INSERT (`load_batch` + строки `plan_output_fact` двух частей + заголовок
`plan_version` + набор входов + снимок сверки), без БД и времени (`as_of` —
фиксированный параметр). Эталон — `tests/golden/plan_version_write_payload.json`;
`Decimal` строкой: масштаб — часть контракта мер.

Операнды — тот же мир, что интеграционная фикстура `test_plan_versions.world`
(ручной расчёт в её `EXPECTED_ORDERS`/`EXPECTED_OUTPUT`/`EXPECTED_BALANCES`),
поэтому эталон сверяем и с ручными числами: свёртка сервера ≠ «что-то записалось»,
а ровно витрина, на которой подтвердили.

035/П.4 («эталон — цепочка — факт», решения 16.12): СОСТАВ ПАЧКИ — ОТ ЦЕПОЧКИ.
`declared_batch_ids` — не «пачки текущей пары», а набор входов записи версии:
КЛИЕНТ собирает его от scoped-выдачи `release-plan` по `version_batch_id`
(входы пачек ВЫБРАННОЙ версии с перекрытием по max(batch_id) внутри набора —
сервер `_formation_batch_ids`) + батчи действующих строк снимка (правки «между
планами» текущей пары) + НОВАЯ пачка (после POST /declared-inputs/load) —
запись в корректировке несёт ВСЕ накопленные корректировки (живой дефект 6).
Серверная сборка payload от этого НЕ менялась: структура тела и контракты
019/027 прежние («Что точно не входит» брифа), golden зафиксировал её ДО 034
(набор входов) и 034 (parent_batch_id) — смена только в СМЫСЛЕ состава. Эталон
поэтому НЕ переписан: JSON структурно идентичен, обновление — семантика
фикстуры: [9, 12] = вход последней версии (из `plan_version_input` её записи)
+ новая пачка (12) — накопление по цепочке. Идемпотентность повтора
(027/REQ-8) сохранена: client_ref-состав НЕ менялся структурно —
детерминированный ключ фронт строит от (эталон, слепок, родитель, строки
пачки, комментарий), набор входов в ключ НЕ входит (входы — производные
операндов, ключ уже различает тела с их помощью) — повтор «Сохранить» без
изменений даёт тот же ключ → 200 существующей (сервер `_resolve_existing`,
интеграционно: `test_plan_versions.test_idempotent_repeat_returns_same_version`).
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
)
from app.planning.screen_version import (
    build_plan_version_payload,
    parse_plan_version_body,
    payload_to_jsonable,
)

GOLDEN = Path(__file__).parent / "golden" / "plan_version_write_payload.json"

AS_OF = date(2026, 12, 1)
IDENTITY = "identity-golden"

DOCUMENT = {
    "client_ref": "golden-pv-1",
    "capture_id": 77,
    "basis_batch_id": 500,
    "parent_batch_id": 499,
    # 035/П.4: набор входов — ОТ ЦЕПОЧКИ: 9 — вход последней версии (пачка из
    # `plan_version_input` её записи, воспроизведение по version_batch_id),
    # 12 — НОВАЯ пачка правок (после POST входов; правки «между планами»
    # текущей пары вошли бы тем же путём — батчи действующих строк снимка).
    "declared_batch_ids": [9, 12],
    "months": ["2026-12-01", "2027-01-01", "2027-02-01"],
    "locks": [False, True, True],
    "ost_assign": "2027-01-01",
    "plan_identity": None,
    "comment": "эталон записи версии из экрана",
}


def _operands(body) -> ScreenOperands:
    """Мир golden-фикстуры: слепок (ЗУ/остатки/запуск/брак) + базис (ПП) + входы.

    Значения — суммы `world` из `test_plan_versions.py`: (ВЭД, 00001) —
    ПП 80/60/40, ЗУ 100/50, остатки 30 (дек), запуск 200 − брак 20 (янв);
    (Розница, 00002) — ЗУ 10 (дек, без ПП — влитие недобора в M1);
    корректировка +10 (янв), перенос 25 (янв → фев).

    031/П.4: `gold` задаёт СЕРВЕР (`load_operands` по `metal_of` имени
    справочника) — операнды повторяют его: 00001 «Бриллианты» и 00002
    «Массовка» — золото; добавленная серебро-группа 00006 «Серебро»
    (запуск 50, брак 5 — только в январе) в gold НЕ входит: в плане выпуска
    записывается, в balances сверки — нет (прежде gold был пуст → fallback
    «все группы» писал бы и серебро)."""
    return ScreenOperands(
        months=body.months,
        rows=(
            OrdersRowOperands(
                direction="ВЭД",
                group="00001",
                months={
                    date(2026, 12, 1): OrdersMonthOperands(
                        Decimal("80.00"), Decimal("100.000"), Decimal("30.000")
                    ),
                    date(2027, 1, 1): OrdersMonthOperands(
                        Decimal("60.00"), Decimal("50.000"), None
                    ),
                    date(2027, 2, 1): OrdersMonthOperands(Decimal("40.00"), None, None),
                },
            ),
            OrdersRowOperands(
                direction="Розница",
                group="00002",
                months={
                    date(2026, 12, 1): OrdersMonthOperands(None, Decimal("10.000"), None)
                },
            ),
        ),
        groups=(
            GroupOperands(
                group="00001",
                months={
                    date(2027, 1, 1): GroupMonthOperands(
                        Decimal("200.000"), Decimal("20.000")
                    )
                },
            ),
            GroupOperands(group="00002", months={}),
            GroupOperands(
                group="00006",
                months={
                    date(2027, 1, 1): GroupMonthOperands(
                        Decimal("50.000"), Decimal("5.000")
                    )
                },
            ),
        ),
        corrections=(
            ManualCorrection("ВЭД", "00001", date(2027, 1, 1), Decimal("10.000")),
        ),
        transfers=(
            ManualTransfer("00001", date(2027, 1, 1), date(2027, 2, 1), Decimal("25.000")),
        ),
        locks=body.locks,
        ost_assign=body.ost_assign,
        gold=frozenset({"00001", "00002"}),
    )


def _actual() -> dict:
    body = parse_plan_version_body(DOCUMENT)
    operands = _operands(body)
    rollup = compute_rollup(operands)
    payload = build_plan_version_payload(
        operands,
        rollup,
        body,
        loaded_by="op@karatov.co",
        plan_identity=IDENTITY,
        as_of=AS_OF,
    )
    return payload_to_jsonable(payload)


def test_plan_version_payload_matches_golden() -> None:
    actual = _actual()
    assert actual == json.loads(GOLDEN.read_text(encoding="utf-8"))


def test_golden_payload_carries_hand_computed_screen() -> None:
    """Эталон — витрина из ручного расчёта фикстуры: числа НЕ «как записалось».

    План заказов — реальные коды направлений (ВЭД/Розница), план выпуска —
    сентинел «Итого»; месяц с pn ≠ 0 без собственных операндов (влитие недобора
    закрытого декабря в январь: −10) записывается — записанный план обязан
    совпадать с предпросмотром (REQ-8, паритет).
    """
    actual = _actual()

    orders = {
        (row["direction_code"], row["analytic_group_code"], row["period"]): row["mass_g"]
        for row in actual["facts"]
        if row["direction_code"] != "Итого"
    }
    assert orders == {
        ("ВЭД", "00001", "2026-12-01"): "100.00",
        ("ВЭД", "00001", "2027-01-01"): "50.00",
        ("ВЭД", "00001", "2027-02-01"): "40.00",
        ("Розница", "00002", "2026-12-01"): "10.00",
        ("Розница", "00002", "2027-01-01"): "-10.00",
    }
    output = {
        (row["analytic_group_code"], row["period"]): row["mass_g"]
        for row in actual["facts"]
        if row["direction_code"] == "Итого"
    }
    # Серебро 00006 — в плане выпуска (запуск − брак = 45), в balances — НЕТ.
    assert output == {
        ("00001", "2027-01-01"): "185.00",
        ("00001", "2027-02-01"): "65.00",
        ("00002", "2027-01-01"): "-10.00",
        ("00006", "2027-01-01"): "45.00",
    }
    balances = {
        (row["period"], row["analytic_group_code"]): (
            row["delta_orders"],
            row["delta_output"],
            row["divergence"],
        )
        for row in actual["balances"]
    }
    # Балансы — только золото-группы (031/П.4): серебро 00006 не входит.
    assert balances == {
        ("2027-01-01", "00001"): ("-50.00", "185.00", "-235.00"),
        ("2027-02-01", "00001"): ("-10.00", "-120.00", "110.00"),
        ("2027-01-01", "00002"): ("-20.00", "-10.00", "-10.00"),
        ("2027-02-01", "00002"): ("10.00", "10.00", "0.00"),
    }
    # Заголовок: черновик, операнды-ссылки (эталон + родитель 034/П.2), набор входов.
    # parent_batch_id в эталоне с 034: «поверх чего пишем» — NULL допустим,
    # экранные записи несут всегда (здесь 499 — свежая версия оси).
    # 035/П.4: набор входов — ОТ ЦЕПОЧКИ (накопление): входы последней версии +
    # новая пачка; состав собирает клиент от scoped-выдачи version_batch_id —
    # структурно payload не менялся, изменился СМЫСЛ состава.
    assert actual["version"]["status"] == "draft"
    assert actual["version"]["plan_identity"] == IDENTITY
    assert actual["inputs"] == [{"declared_batch_id": 9}, {"declared_batch_id": 12}]
    assert actual["batch"]["source_file"] == "screen"
    assert actual["batch"]["row_count"] == len(actual["facts"])

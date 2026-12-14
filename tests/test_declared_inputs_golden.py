"""Golden-master нагрузки записи регистра объявленных входов (фича 019, US1/US2).

`[Δ]`-путь записи обязан иметь эталон (конституция III). Предмет — ЧИСТАЯ
`build_declared_payload` (+ `payload_to_jsonable`): ровно то, что уйдёт в INSERT,
без БД и времени. Эталоны — `tests/golden/declared_inputs_write_payload_*.json`;
`Decimal` строкой: масштаб — часть контракта мер.
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from app.declared_inputs.models import parse_declared_body
from app.declared_inputs.writer import build_declared_payload, payload_to_jsonable

GOLDEN_DIR = Path(__file__).parent / "golden"

# 032/П.1: тела несут метку формирования (базис 12, слепок 43) — контекст экрана
# в момент записи; у TRANSFER_BODY метка осознанно от ПЕРВОЙ строки (строки несут
# свои Р-3-ссылки, метка — контекст сессии, расхождение легально контрактом).
CORRECTION_BODY = {
    "client_ref": "golden-correction",
    "basis_batch_id": 12,
    "capture_id": 43,
    "rows": [
        {
            "period": "2026-12-01",
            "request_period": "2026-12-01",
            "direction_code": "Розница",
            "analytic_group_code": "00001",
            "mass_g": "1500.000",
            "origin": "manual",
            "capture_id": 43,
            "load_batch_id": 12,
            "external_ref": "письмо №58",
        }
    ],
}

# Вторая правка того же кортежа (old = действующее до неё) + перенос в одной пачке:
# аудит с НЕ-NULL old и вторая ось в строках — оба аспекта попадают в эталон.
TRANSFER_BODY = {
    "client_ref": "golden-transfer",
    "reverts_batch_id": 3,
    "basis_batch_id": 12,
    "capture_id": 43,
    "rows": [
        {
            "period": "2026-12-01",
            "request_period": "2026-12-01",
            "direction_code": "Розница",
            "analytic_group_code": "00001",
            "mass_g": "700.000",
            "origin": "manual",
            "capture_id": 43,
            "load_batch_id": 12,
            "external_ref": "письмо №61",
        },
        {
            "period": "2026-12-01",
            "request_period": "2026-11-01",
            "direction_code": "Е-ком",
            "analytic_group_code": "00002",
            "mass_g": "300.000",
            "origin": "calculated",
            "capture_id": 44,
            "load_batch_id": 13,
            "external_ref": "перенос по звонку 17.11",
        },
    ],
}


# 030/П.2: минус-корректировка (оси равны) — аддитивная дельта; дубли полного ключа
# с базовой пачкой нет, old = NULL (первая правка этого ключа в пачке).
NEGATIVE_CORRECTION_BODY = {
    "client_ref": "golden-negative-correction",
    "basis_batch_id": 12,
    "capture_id": 43,
    "rows": [
        {
            "period": "2026-12-01",
            "request_period": "2026-12-01",
            "direction_code": "Розница",
            "analytic_group_code": "00001",
            "mass_g": "-500.000",
            "origin": "manual",
            "capture_id": 43,
            "load_batch_id": 12,
            "external_ref": "звонок: клиент заказал меньше",
        }
    ],
}


def _payload_jsonable(document: dict, current_values: dict) -> dict:
    body = parse_declared_body(document)
    from decimal import Decimal

    values = {
        (date.fromisoformat(period), date.fromisoformat(request), direction, group): (
            None if value is None else Decimal(value)
        )
        for (period, request, direction, group), value in current_values.items()
    }
    payload = build_declared_payload(body, loaded_by="op@karatov.co", current_values=values)
    return payload_to_jsonable(payload)


def test_correction_payload_matches_golden() -> None:
    golden = GOLDEN_DIR / "declared_inputs_write_payload_correction.json"
    actual = _payload_jsonable(CORRECTION_BODY, current_values={})
    assert actual == json.loads(golden.read_text(encoding="utf-8"))


def test_negative_correction_payload_matches_golden() -> None:
    """030/П.2: минус-корректировка проходит сборку нагрузки записи без изменений
    формы — знак живёт только в значении (и в правиле строки, не в payload)."""
    golden = GOLDEN_DIR / "declared_inputs_write_payload_negative_correction.json"
    actual = _payload_jsonable(NEGATIVE_CORRECTION_BODY, current_values={})
    assert actual == json.loads(golden.read_text(encoding="utf-8"))


def test_transfer_payload_matches_golden() -> None:
    golden = GOLDEN_DIR / "declared_inputs_write_payload_transfer.json"
    current_values = {
        # Корректировка уже действовала (вторая правка): old ≠ NULL; у переноса —
        # первая правка его полного ключа: old = None (NULL ≠ 0).
        ("2026-12-01", "2026-12-01", "Розница", "00001"): "1500.000",
    }
    actual = _payload_jsonable(TRANSFER_BODY, current_values=current_values)
    assert actual == json.loads(golden.read_text(encoding="utf-8"))

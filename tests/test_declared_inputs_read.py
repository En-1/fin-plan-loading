"""Read-API регистра объявленных входов (фича 019, US5).

Четыре эндпоинта из контракта: версии, строки версии, действующие значения, аудит.
Проверяются формы ответов (поля, порядок, пагинация, total), меры строкой с тремя
знаками, NULL-семантика аудита, 404 и гард (401 без токена).
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

import pytest

from db.models import CaptureBatch, LoadBatch
from tests.test_declared_inputs_write import LOAD_URL, _row

BASE = "/api/v1/fin-plan/declared-inputs"


@pytest.fixture
async def populated(planning_sessionmaker):
    """Операнды + три правки: корректировка → вторая правка → откат-перенос."""
    async with planning_sessionmaker() as session:
        session.add(
            CaptureBatch(
                capture_id=43,
                as_of=datetime(2026, 11, 17, 6, 0, 0),
                grain="detail",
                fingerprint="ab" * 32,
                row_count=1,
                checksum_qty_pcs=Decimal("1.000"),
                checksum_mass_g=Decimal("2.000"),
                status="accepted",
                loaded_by="finplan-job@karatov.co",
            )
        )
        session.add(
            LoadBatch(
                id=12,
                loaded_at=datetime(2026, 11, 10, 8, 0, 0),
                loaded_by="op@karatov.co",
                source_file="operational.xlsx",
                param_year=2027,
                param_plan_kind="Оперативный",
                as_of=date(2026, 11, 10),
                row_count=10,
                status="succeeded",
            )
        )
        await session.commit()
    return planning_sessionmaker


@pytest.fixture
async def with_history(planning_client, auth_headers, populated):
    first = await planning_client.post(
        LOAD_URL, headers=auth_headers, json={"client_ref": "r-1", "rows": [_row(mass_g="500.000")]}
    )
    second = await planning_client.post(
        LOAD_URL, headers=auth_headers, json={"client_ref": "r-2", "rows": [_row(mass_g="2500.000")]}
    )
    third = await planning_client.post(
        LOAD_URL,
        headers=auth_headers,
        json={
            "client_ref": "r-3",
            "reverts_batch_id": first.json()["batch_id"],
            "rows": [
                _row(mass_g="500.000", external_ref="отмена письма №58"),
                _row(
                    request_period="2026-11-01",
                    direction_code="Е-ком",
                    analytic_group_code="00002",
                    mass_g="300.000",
                    external_ref="перенос по звонку",
                ),
            ],
        },
    )
    assert first.status_code == second.status_code == third.status_code == 200
    return planning_client, auth_headers


async def test_batches_list_newest_first_with_pagination(with_history) -> None:
    client, headers = with_history
    response = await client.get(f"{BASE}/batches", headers=headers, params={"limit": 2})
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 3 and body["limit"] == 2
    ids = [item["batch_id"] for item in body["items"]]
    assert ids == sorted(ids, reverse=True)

    page2 = await client.get(
        f"{BASE}/batches", headers=headers, params={"limit": 2, "offset": 2}
    )
    assert len(page2.json()["items"]) == 1

    item = body["items"][0]
    for field in ("batch_id", "client_ref", "row_count", "status", "loaded_at", "loaded_by"):
        assert field in item


async def test_rows_of_version_ordered_with_external_ref(with_history) -> None:
    client, headers = with_history
    batches = (await client.get(f"{BASE}/batches", headers=headers)).json()["items"]
    revert_batch = batches[0]  # свежая версия — откат с переносом (2 строки)

    response = await client.get(
        f"{BASE}/batches/rows",
        headers=headers,
        params={"batch_id": revert_batch["batch_id"]},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 2
    row_nos = [item["row_no"] for item in body["items"]]
    assert row_nos == [1, 2]
    first_row = body["items"][0]
    for field in (
        "period",
        "request_period",
        "direction_code",
        "analytic_group_code",
        "mass_g",
        "origin",
        "capture_id",
        "load_batch_id",
        "external_ref",
    ):
        assert field in first_row
    assert first_row["external_ref"] == "отмена письма №58"

    paged = await client.get(
        f"{BASE}/batches/rows",
        headers=headers,
        params={"batch_id": revert_batch["batch_id"], "limit": 1, "offset": 1},
    )
    assert paged.json()["items"][0]["row_no"] == 2


async def test_rows_of_missing_batch_is_404(with_history) -> None:
    client, headers = with_history
    response = await client.get(
        f"{BASE}/batches/rows", headers=headers, params={"batch_id": 999}
    )
    assert response.status_code == 404


async def test_current_returns_last_edit_per_full_key(with_history) -> None:
    client, headers = with_history
    response = await client.get(f"{BASE}/current", headers=headers)
    assert response.status_code == 200
    items = response.json()["items"]
    assert response.json()["total"] == 2

    correction = next(i for i in items if i["request_period"] == "2026-12-01")
    assert correction["mass_g"] == "500.000"  # откат вернул прежний абсолют
    assert correction["origin"] == "manual"
    assert correction["capture_id"] == 43 and correction["load_batch_id"] == 12
    assert correction["batch_id"] == 3  # последняя версия ключа

    transfer = next(i for i in items if i["request_period"] == "2026-11-01")
    assert transfer["direction_code"] == "Е-ком"
    assert transfer["mass_g"] == "300.000"

    filtered = await client.get(
        f"{BASE}/current",
        headers=headers,
        params={"direction_code": "Е-ком"},
    )
    assert filtered.json()["total"] == 1
    assert filtered.json()["items"][0]["mass_g"] == "300.000"


async def test_audit_chain_old_new_and_reverts(with_history) -> None:
    client, headers = with_history
    response = await client.get(
        f"{BASE}/audit",
        headers=headers,
        params={
            "period": "2026-12-01",
            "request_period": "2026-12-01",
            "direction_code": "Розница",
            "analytic_group_code": "00001",
        },
    )
    assert response.status_code == 200
    items = response.json()["items"]
    assert len(items) == 3  # свежие первыми

    oldest, middle, newest = reversed(items)
    assert oldest["old_mass_g"] is None  # первая правка: NULL ≠ 0
    assert oldest["new_mass_g"] == "500.000"
    assert middle["old_mass_g"] == "500.000"
    assert middle["new_mass_g"] == "2500.000"
    assert newest["reverts_batch_id"] == 1  # откат указывает на первую версию
    assert newest["new_mass_g"] == "500.000"
    assert newest["old_mass_g"] == "2500.000"  # откатывает СРЕДНЮЮ правку, не первую

    by_batch = await client.get(
        f"{BASE}/audit", headers=headers, params={"batch_id": 2}
    )
    assert by_batch.json()["total"] == 1
    assert by_batch.json()["items"][0]["new_mass_g"] == "2500.000"


async def test_empty_filters_return_empty_items(planning_client, auth_headers, populated) -> None:
    for path in ("/current", "/audit"):
        response = await planning_client.get(f"{BASE}{path}", headers=auth_headers)
        assert response.status_code == 200
        assert response.json()["items"] == [] and response.json()["total"] == 0


async def test_all_endpoints_require_auth(planning_client, populated) -> None:
    """Гард на роутере: без токена — 401 на каждом пути, включая write (П5)."""
    cases = [
        ("get", f"{BASE}/batches", None),
        ("get", f"{BASE}/batches/rows?batch_id=1", None),
        ("get", f"{BASE}/current", None),
        ("get", f"{BASE}/audit", None),
        ("post", LOAD_URL, {"client_ref": "x", "rows": []}),
    ]
    for method, url, payload in cases:
        call = getattr(planning_client, method)
        response = await call(url, json=payload) if payload else await call(url)
        assert response.status_code == 401, f"{url} без токена отдал {response.status_code}"


async def test_current_filter_mid_month_is_422(with_history) -> None:
    """N4: read-фильтры периодов — та же месячная сетка (первый день), опечатка
    получается отказом, а не молчаливо пустым списком."""
    client, headers = with_history
    for path in ("/current", "/audit"):
        response = await client.get(
            f"{BASE}{path}", headers=headers, params={"period": "2026-12-15"}
        )
        assert response.status_code == 422, response.text
        assert "первый день месяца" in response.json()["detail"]

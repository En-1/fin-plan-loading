"""CRUD справочников и валидация по мета-реестру."""
from __future__ import annotations

from decimal import Decimal

import pytest

BASE = "/api/v1/fin-plan/dictionaries"


async def test_meta_lists_all_dictionaries(client, auth_headers):
    r = await client.get(f"{BASE}/meta", headers=auth_headers)
    assert r.status_code == 200
    names = {d["name"] for d in r.json()["dictionaries"]}
    assert names == {"cfo", "budget-items", "currencies", "scrap-rates"}


async def test_unknown_dictionary_returns_404(client, auth_headers):
    r = await client.get(f"{BASE}/nope", headers=auth_headers)
    assert r.status_code == 404


async def test_empty_dictionary(client, auth_headers):
    r = await client.get(f"{BASE}/cfo", headers=auth_headers)
    assert r.status_code == 200
    assert r.json() == {
        "name": "cfo",
        "title_ru": "Центры финансовой ответственности",
        "total": 0,
        "limit": 100,
        "offset": 0,
        "items": [],
    }


async def test_create_read_update_delete(client, auth_headers):
    created = await client.post(
        f"{BASE}/cfo",
        headers=auth_headers,
        json={"code": "ЦФО-01", "name": "Розница", "is_active": True},
    )
    assert created.status_code == 201
    item = created.json()
    assert item["code"] == "ЦФО-01"
    assert item["name"] == "Розница"

    listed = await client.get(f"{BASE}/cfo", headers=auth_headers)
    assert listed.json()["total"] == 1

    updated = await client.put(
        f"{BASE}/cfo/{item['id']}",
        headers=auth_headers,
        json={"name": "Розничная сеть", "is_active": False},
    )
    assert updated.status_code == 200
    assert updated.json()["name"] == "Розничная сеть"
    assert updated.json()["is_active"] is False
    # Непереданное поле не должно затираться.
    assert updated.json()["code"] == "ЦФО-01"

    deleted = await client.delete(f"{BASE}/cfo/{item['id']}", headers=auth_headers)
    assert deleted.status_code == 204
    assert (await client.get(f"{BASE}/cfo", headers=auth_headers)).json()["total"] == 0


async def test_duplicate_code_returns_409(client, auth_headers):
    payload = {"code": "KZT", "name": "Тенге"}
    first = await client.post(f"{BASE}/currencies", headers=auth_headers, json=payload)
    assert first.status_code == 201
    second = await client.post(f"{BASE}/currencies", headers=auth_headers, json=payload)
    assert second.status_code == 409


async def test_missing_required_field_returns_422(client, auth_headers):
    r = await client.post(f"{BASE}/cfo", headers=auth_headers, json={"name": "Без кода"})
    assert r.status_code == 422


async def test_unknown_field_returns_422(client, auth_headers):
    r = await client.post(
        f"{BASE}/cfo",
        headers=auth_headers,
        json={"code": "X", "name": "Y", "salary": 100},
    )
    assert r.status_code == 422


async def test_select_field_rejects_unknown_value(client, auth_headers):
    r = await client.post(
        f"{BASE}/budget-items",
        headers=auth_headers,
        json={"code": "B1", "name": "Аренда", "kind": "мимо"},
    )
    assert r.status_code == 422


async def test_select_field_accepts_known_value(client, auth_headers):
    r = await client.post(
        f"{BASE}/budget-items",
        headers=auth_headers,
        json={"code": "B1", "name": "Аренда", "kind": "expense"},
    )
    assert r.status_code == 201
    assert r.json()["kind"] == "expense"


async def test_search_filters_by_code_and_name(client, auth_headers):
    for code, name in [("A1", "Аренда офиса"), ("B2", "Реклама")]:
        await client.post(
            f"{BASE}/budget-items",
            headers=auth_headers,
            json={"code": code, "name": name, "kind": "expense"},
        )

    by_name = await client.get(f"{BASE}/budget-items?q=Реклама", headers=auth_headers)
    assert [i["code"] for i in by_name.json()["items"]] == ["B2"]

    by_code = await client.get(f"{BASE}/budget-items?q=A1", headers=auth_headers)
    assert [i["name"] for i in by_code.json()["items"]] == ["Аренда офиса"]


async def test_update_missing_item_returns_404(client, auth_headers):
    r = await client.put(f"{BASE}/cfo/999", headers=auth_headers, json={"name": "X"})
    assert r.status_code == 404


# --- 033/REQ-3: справочник «% планового брака» -----------------------------------


async def test_scrap_rates_crud_roundtrip(planning_client, auth_headers):
    """«Проценты планового брака»: доли групп редактируются через экран
    справочников — метой управляет реестр, фронт форму строит по /meta
    (AGENTS-паттерн «добавить справочник»). Ключ — код группы, доля одна.
    Мир — planning-фикстура: FK доли ссылается на зеркало групп (0002),
    PRAGMA foreign_keys=ON в тестах честно проверяет адрес ссылки."""
    client = planning_client
    created = await client.post(
        f"{BASE}/scrap-rates",
        headers=auth_headers,
        json={"analytic_group_code": "00001", "rate": 0.05},
    )
    assert created.status_code == 201, created.text
    item = created.json()
    assert item["analytic_group_code"] == "00001"
    # Число на проводе: pydantic v2 (Dict[str, Any]) отдаёт Decimal строкой с
    # масштабом колонки — «0.0500»; сверяем значением, не форматом драйвера.
    assert Decimal(str(item["rate"])) == Decimal("0.05")

    # Вторая группа — легально (UNIQUE по группе, не по таблице).
    second = await client.post(
        f"{BASE}/scrap-rates",
        headers=auth_headers,
        json={"analytic_group_code": "00002", "rate": 0.1},
    )
    assert second.status_code == 201

    # Дубль группы — 409 (уникальность кода).
    duplicate = await client.post(
        f"{BASE}/scrap-rates",
        headers=auth_headers,
        json={"analytic_group_code": "00001", "rate": 0.2},
    )
    assert duplicate.status_code == 409

    listed = await client.get(f"{BASE}/scrap-rates", headers=auth_headers)
    assert listed.status_code == 200
    assert listed.json()["total"] == 2
    # Сортировка по коду группы (order_by реестра).
    assert [i["analytic_group_code"] for i in listed.json()["items"]] == [
        "00001",
        "00002",
    ]

    updated = await client.put(
        f"{BASE}/scrap-rates/{item['id']}",
        headers=auth_headers,
        json={"rate": 0.15},
    )
    assert updated.status_code == 200
    assert Decimal(str(updated.json()["rate"])) == Decimal("0.15")
    # Непереданный код группы не затирается.
    assert updated.json()["analytic_group_code"] == "00001"

    deleted = await client.delete(
        f"{BASE}/scrap-rates/{second.json()['id']}", headers=auth_headers
    )
    assert deleted.status_code == 204
    remaining = await client.get(f"{BASE}/scrap-rates", headers=auth_headers)
    assert [Decimal(str(i["rate"])) for i in remaining.json()["items"]] == [Decimal("0.15")]


async def test_scrap_rate_missing_required_field_returns_422(client, auth_headers):
    r = await client.post(
        f"{BASE}/scrap-rates",
        headers=auth_headers,
        json={"analytic_group_code": "00001"},
    )
    assert r.status_code == 422


# --- 033/REQ-3 (review к.1): доля проверяется на проводе -----------------------


@pytest.mark.parametrize("bad_rate", ["abc", -0.1, 1.5, 5])
async def test_scrap_rate_invalid_value_returns_422(client, auth_headers, bad_rate):
    """Поле `number` валидируется в `_clean_payload`: не-число («abc» прежде ушло
    бы в MS SQL → 500), отрицательная доля и выход за 0..1 (5 вместо 0.05 уводила
    бы ПВ в минус) → 422. До БД дело не доходит — мир `client` без зеркала групп,
    FK не срабатывает."""
    r = await client.post(
        f"{BASE}/scrap-rates",
        headers=auth_headers,
        json={"analytic_group_code": "00001", "rate": bad_rate},
    )
    assert r.status_code == 422, r.text


async def test_scrap_rate_bounds_accepted_and_bad_update_keeps_row(
    planning_client, auth_headers
):
    """Границы включительные (0 и 1 — легальные доли, строка «0.05» с формы —
    тоже); неверная ставка в PUT → 422, строка не тронута: создание и правка
    идут через один `_clean_payload`."""
    client = planning_client
    created = await client.post(
        f"{BASE}/scrap-rates",
        headers=auth_headers,
        json={"analytic_group_code": "00001", "rate": "0.05"},
    )
    assert created.status_code == 201, created.text
    item_id = created.json()["id"]
    assert Decimal(str(created.json()["rate"])) == Decimal("0.05")

    for edge in (0, 1):
        r = await client.put(
            f"{BASE}/scrap-rates/{item_id}", headers=auth_headers, json={"rate": edge}
        )
        assert r.status_code == 200, r.text
        assert Decimal(str(r.json()["rate"])) == Decimal(str(edge))

    for bad_rate in ("abc", 5, -0.1):
        r = await client.put(
            f"{BASE}/scrap-rates/{item_id}", headers=auth_headers, json={"rate": bad_rate}
        )
        assert r.status_code == 422, r.text
    listed = await client.get(f"{BASE}/scrap-rates", headers=auth_headers)
    assert [Decimal(str(i["rate"])) for i in listed.json()["items"]] == [Decimal("1")]

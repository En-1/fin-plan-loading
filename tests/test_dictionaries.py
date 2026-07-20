"""CRUD справочников и валидация по мета-реестру."""
from __future__ import annotations

BASE = "/api/v1/fin-plan/dictionaries"


async def test_meta_lists_all_dictionaries(client, auth_headers):
    r = await client.get(f"{BASE}/meta", headers=auth_headers)
    assert r.status_code == 200
    names = {d["name"] for d in r.json()["dictionaries"]}
    assert names == {"cfo", "budget-items", "currencies"}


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

"""GET /plan-output/dictionaries (F7) — плановые справочники для формы загрузки.

specs/005-veb-zagruzka-plana/contracts/dictionaries-endpoint-v1.md: только чтение, гард
роутера, форма ответа — четыре списка {code, name, is_active}.
"""
from __future__ import annotations

from tests.fixtures_planning import (
    DICT_ANALYTIC_GROUPS,
    DICT_DIRECTIONS,
    DICT_INDICATORS,
    DICT_PLAN_KINDS,
)

BASE = "/api/v1/fin-plan/plan-output"


async def test_dictionaries_returns_four_lists(planning_client, auth_headers):
    r = await planning_client.get(f"{BASE}/dictionaries", headers=auth_headers)
    assert r.status_code == 200
    body = r.json()
    assert set(body.keys()) == {"plan_kind", "direction", "indicator", "analytic_group"}

    assert body["plan_kind"] == [
        {"code": code, "name": name, "is_active": True}
        for code, name in sorted(DICT_PLAN_KINDS)
    ]
    assert body["indicator"] == [
        {"code": code, "name": name, "is_active": True}
        for code, name in sorted(DICT_INDICATORS)
    ]
    assert [item["code"] for item in body["direction"]] == sorted(
        code for code, _ in DICT_DIRECTIONS
    )
    assert [item["code"] for item in body["analytic_group"]] == sorted(
        code for code, _ in DICT_ANALYTIC_GROUPS
    )
    # Только три поля на элемент — без служебных id/created_at/updated_at.
    assert set(body["plan_kind"][0].keys()) == {"code", "name", "is_active"}


async def test_dictionaries_requires_auth(planning_client):
    r = await planning_client.get(f"{BASE}/dictionaries")
    assert r.status_code == 401


async def test_dictionaries_empty_when_no_seed(client, auth_headers):
    """БД без засеянных справочников (фикстура `client`) — списки пустые, не ошибка."""
    r = await client.get(f"{BASE}/dictionaries", headers=auth_headers)
    assert r.status_code == 200
    assert r.json() == {"plan_kind": [], "direction": [], "indicator": [], "analytic_group": []}

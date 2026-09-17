"""GET /plan-output/dictionaries (F7) — плановые справочники для формы загрузки.

specs/005-veb-zagruzka-plana/contracts/dictionaries-endpoint-v1.md: только чтение, гард
роутера, форма ответа — четыре списка {code, name, is_active} (F9.3: + `contract_type` той же
формы, + `measure`/`indicator_measure` другой формы — specs/012-interfeys-mery-vid-dogovora/
contracts/api-additions.md AR-2).
"""
from __future__ import annotations

from tests.fixtures_planning import (
    DICT_ANALYTIC_GROUPS,
    DICT_CONTRACT_TYPES,
    DICT_DIRECTIONS,
    DICT_INDICATOR_MEASURES,
    DICT_INDICATORS,
    DICT_MEASURES,
    DICT_PLAN_KINDS,
)

BASE = "/api/v1/fin-plan/plan-output"

#: Порядок мер в ответе — как в `measures.MEASURE_CODES`, не по алфавиту `code` (research.md R2
#: specs/012-.../): `DICT_MEASURES` уже перечислен в этом порядке в фикстурах.
_MEASURE_CODE_ORDER = [code for code, *_ in DICT_MEASURES]


async def test_dictionaries_returns_seven_lists(planning_client, auth_headers):
    r = await planning_client.get(f"{BASE}/dictionaries", headers=auth_headers)
    assert r.status_code == 200
    body = r.json()
    assert set(body.keys()) == {
        "plan_kind",
        "direction",
        "indicator",
        "analytic_group",
        "contract_type",
        "measure",
        "indicator_measure",
    }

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
    assert body["contract_type"] == [
        {"code": code, "name": name, "is_active": True}
        for code, name in sorted(DICT_CONTRACT_TYPES)
    ]
    # Только три поля на элемент — без служебных id/created_at/updated_at.
    assert set(body["plan_kind"][0].keys()) == {"code", "name", "is_active"}


async def test_dictionaries_measure_list_ordered_and_shaped(planning_client, auth_headers):
    r = await planning_client.get(f"{BASE}/dictionaries", headers=auth_headers)
    body = r.json()

    assert [m["code"] for m in body["measure"]] == _MEASURE_CODE_ORDER
    by_code = {m["code"]: m for m in body["measure"]}
    for code, name, unit, is_additive in DICT_MEASURES:
        assert by_code[code] == {
            "code": code,
            "name": name,
            "unit": unit,
            "is_additive": is_additive,
            "is_active": True,
        }


async def test_dictionaries_indicator_measure_matches_declaration(planning_client, auth_headers):
    r = await planning_client.get(f"{BASE}/dictionaries", headers=auth_headers)
    body = r.json()

    expected: dict[str, list[str]] = {}
    for indicator, measure in DICT_INDICATOR_MEASURES:
        expected.setdefault(indicator, []).append(measure)
    for codes in expected.values():
        codes.sort(key=_MEASURE_CODE_ORDER.index)

    by_indicator = {entry["indicator_code"]: entry["measure_codes"] for entry in body["indicator_measure"]}
    assert by_indicator == expected
    # Снимок §2.1 consumer-guide.md — держим тест привязанным к документу, не только к фикстуре.
    assert by_indicator["План выпуска"] == ["mass_g", "mass_fine_g"]
    assert by_indicator["План остатков"] == ["mass_g"]
    assert by_indicator["План оборачиваемости"] == ["turnover_months"]
    assert by_indicator["План продаж"] == ["mass_g", "revenue", "margin"]


async def test_dictionaries_requires_auth(planning_client):
    r = await planning_client.get(f"{BASE}/dictionaries")
    assert r.status_code == 401


async def test_dictionaries_empty_when_no_seed(client, auth_headers):
    """БД без засеянных справочников (фикстура `client`) — списки пустые, не ошибка."""
    r = await client.get(f"{BASE}/dictionaries", headers=auth_headers)
    assert r.status_code == 200
    assert r.json() == {
        "plan_kind": [],
        "direction": [],
        "indicator": [],
        "analytic_group": [],
        "contract_type": [],
        "measure": [],
        "indicator_measure": [],
    }

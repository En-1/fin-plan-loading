"""Эндпоинт сверки плана выпуска с источником (F5) — HTTP-слой.

specs/004-sverka-s-istochnikom/spec.md: US1 (построчно), US2 (контрольные суммы), US3 (число строк).
Инварианты INV-J…INV-Q — data-model.md §6. БД тестов — SQLite (`planning_sessionmaker`),
справочники засеяны как после миграций 0002 + 0003 (см. `tests/conftest.py`).
"""
from __future__ import annotations

from sqlalchemy import func, select

from db.models import AnalyticGroup, LoadBatch, PlanDirection, PlanOutputFact
from tests.fixtures_planning import annual_fixture_canon_cells, workbook_bytes

LOAD_URL = "/api/v1/fin-plan/plan-output/load"
RECONCILE_URL = "/api/v1/fin-plan/plan-output/reconcile"

XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _upload(cells: dict[str, object], filename: str = "ФинПланГод26.xlsx") -> dict:
    return {"file": (filename, workbook_bytes(cells), XLSX_MIME)}


async def _load_canon(client, auth_headers) -> dict:
    response = await client.post(
        LOAD_URL,
        files=_upload(annual_fixture_canon_cells()),
        data={"year": "2026", "plan_kind": "Годовой"},
        headers=auth_headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


async def _db_snapshot(sessionmaker) -> tuple[int, int, int, int]:
    """Счётчики четырёх таблиц, которых сверка НЕ должна касаться (INV-J)."""
    async with sessionmaker() as session:
        facts = (await session.execute(select(func.count()).select_from(PlanOutputFact))).scalar_one()
        batches = (await session.execute(select(func.count()).select_from(LoadBatch))).scalar_one()
        directions = (
            await session.execute(select(func.count()).select_from(PlanDirection))
        ).scalar_one()
        groups = (
            await session.execute(select(func.count()).select_from(AnalyticGroup))
        ).scalar_one()
    return facts, batches, directions, groups


# --- US1: построчная сверка ---------------------------------------------------


async def test_reconcile_same_file_reports_match(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    loaded = await _load_canon(planning_client, auth_headers)

    response = await planning_client.post(
        RECONCILE_URL,
        files=_upload(annual_fixture_canon_cells()),
        data={"load_batch_id": str(loaded["load_batch_id"])},
        headers=auth_headers,
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "match"
    assert body["row_discrepancies"] == []
    assert body["row_count"] == {
        "source_count": 9,
        "load_batch_row_count": 9,
        "match": True,
    }
    # US2/FR-008: контрольные суммы присутствуют в отчёте даже когда всё совпадает.
    assert len(body["aggregate_checks"]) == 11
    assert all(check["within_tolerance"] for check in body["aggregate_checks"])


async def test_reconcile_detects_value_mismatch_without_reload(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Искажение ОДНОЙ ячейки в файле сверки (без повторной загрузки) → ровно один `value_mismatch`."""
    loaded = await _load_canon(planning_client, auth_headers)

    distorted_cells = annual_fixture_canon_cells()
    distorted_cells["D4"] = 500  # было 100.005 → в регистре 100.01

    response = await planning_client.post(
        RECONCILE_URL,
        files=_upload(distorted_cells),
        data={"load_batch_id": str(loaded["load_batch_id"])},
        headers=auth_headers,
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "discrepancies_found"
    assert len(body["row_discrepancies"]) == 1
    d = body["row_discrepancies"][0]
    assert d["kind"] == "value_mismatch"
    assert d["direction_code"] == "ВЭД"
    assert d["analytic_group_code"] == "Бриллианты"  # исходная метка Excel, не код регистра
    assert d["expected"] == "500.00"
    assert d["actual"] == "100.01"
    assert d["sheet"] and d["row"] and d["column"]


async def test_reconcile_detects_missing_in_registry(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Лишняя листовая ячейка в файле сверки (не грузилась) → `missing_in_registry`."""
    loaded = await _load_canon(planning_client, auth_headers)

    extra_cells = annual_fixture_canon_cells()
    extra_cells["E10"] = 7  # было пусто (PR-EMPTY) — новый лист. факт ОПТ заявки/Цепи/Февраль

    response = await planning_client.post(
        RECONCILE_URL,
        files=_upload(extra_cells),
        data={"load_batch_id": str(loaded["load_batch_id"])},
        headers=auth_headers,
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "discrepancies_found"
    missing = [d for d in body["row_discrepancies"] if d["kind"] == "missing_in_registry"]
    assert len(missing) == 1
    assert missing[0]["direction_code"] == "ОПТ заявки"
    assert missing[0]["analytic_group_code"] == "Цепи"
    assert missing[0]["expected"] == "7.00"
    assert missing[0]["actual"] is None
    assert missing[0]["delta"] is None


# --- US2: контрольные суммы ---------------------------------------------------


async def test_reconcile_aggregate_check_exceeds_tolerance_on_distorted_subtotal(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Искажённый ПОДЫТОГ (не листовая ячейка) → расхождение только среди `aggregate_checks`,
    без `row_discrepancies` и без несовпадения `row_count` (листовые факты не менялись).
    """
    loaded = await _load_canon(planning_client, auth_headers)

    distorted_cells = annual_fixture_canon_cells()
    distorted_cells["D6"] = 99999  # подытог ВЭД/Январь — было 150.1 (не грузится, PR-DROP)

    response = await planning_client.post(
        RECONCILE_URL,
        files=_upload(distorted_cells),
        data={"load_batch_id": str(loaded["load_batch_id"])},
        headers=auth_headers,
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "discrepancies_found"
    assert body["row_discrepancies"] == []  # подытог не листовая ячейка — построчно не задет
    assert body["row_count"]["match"] is True  # число листовых фактов не изменилось

    failing = next(
        c
        for c in body["aggregate_checks"]
        if c["label"] == "подытог направления"
        and c["scope"]["direction_code"] == "ВЭД"
        and c["scope"]["period"] == "2026-01-01"
    )
    assert failing["within_tolerance"] is False
    assert failing["expected"] == "99999"
    assert failing["actual"] == "150.11"  # 100.01 + 50.10 — сумма НЕТРОНУТЫХ листовых фактов
    # Остальные проверки этим искажением не затронуты.
    assert sum(1 for c in body["aggregate_checks"] if not c["within_tolerance"]) == 1


# --- US3: число строк ----------------------------------------------------------


async def test_reconcile_row_count_mismatch_reported(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    loaded = await _load_canon(planning_client, auth_headers)

    extra_cells = annual_fixture_canon_cells()
    extra_cells["E10"] = 7

    response = await planning_client.post(
        RECONCILE_URL,
        files=_upload(extra_cells),
        data={"load_batch_id": str(loaded["load_batch_id"])},
        headers=auth_headers,
    )

    body = response.json()
    assert body["row_count"] == {
        "source_count": 10,
        "load_batch_row_count": 9,
        "match": False,
    }
    assert body["status"] == "discrepancies_found"


# --- Отказы: 404 / 400 / 401 --------------------------------------------------


async def test_reconcile_unknown_load_batch_id_is_404(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    snapshot_before = await _db_snapshot(planning_sessionmaker)

    response = await planning_client.post(
        RECONCILE_URL,
        files=_upload(annual_fixture_canon_cells()),
        data={"load_batch_id": "999"},
        headers=auth_headers,
    )

    assert response.status_code == 404
    assert "999" in response.json()["detail"]
    assert await _db_snapshot(planning_sessionmaker) == snapshot_before


async def test_reconcile_malformed_file_is_400(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    loaded = await _load_canon(planning_client, auth_headers)
    snapshot_before = await _db_snapshot(planning_sessionmaker)

    broken_cells = annual_fixture_canon_cells()
    broken_cells["E3"] = "Февральобре"  # нераспознанный заголовок месяца

    response = await planning_client.post(
        RECONCILE_URL,
        files=_upload(broken_cells),
        data={"load_batch_id": str(loaded["load_batch_id"])},
        headers=auth_headers,
    )

    assert response.status_code == 400
    assert "Нераспознанный заголовок" in response.json()["detail"]
    assert await _db_snapshot(planning_sessionmaker) == snapshot_before


async def test_reconcile_unknown_analytic_group_is_400_with_reconcile_wording(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """FR-014/INV-P: несопоставленная метка — тот же класс отказа, что при загрузке, но со словом
    «Сверка» (не «Загрузка») в сообщении."""
    loaded = await _load_canon(planning_client, auth_headers)
    snapshot_before = await _db_snapshot(planning_sessionmaker)

    bad_group_cells = annual_fixture_canon_cells()
    bad_group_cells["A5"] = "Обручальные кольца"  # нет в справочнике-зеркале

    response = await planning_client.post(
        RECONCILE_URL,
        files=_upload(bad_group_cells),
        data={"load_batch_id": str(loaded["load_batch_id"])},
        headers=auth_headers,
    )

    assert response.status_code == 400
    detail = response.json()["detail"]
    assert "Сверка отклонена целиком" in detail
    assert "reject-don't-map" in detail
    assert await _db_snapshot(planning_sessionmaker) == snapshot_before


async def test_reconcile_requires_authentication(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    loaded = await _load_canon(planning_client, auth_headers)
    snapshot_before = await _db_snapshot(planning_sessionmaker)

    response = await planning_client.post(
        RECONCILE_URL,
        files=_upload(annual_fixture_canon_cells()),
        data={"load_batch_id": str(loaded["load_batch_id"])},
    )

    assert response.status_code == 401
    assert await _db_snapshot(planning_sessionmaker) == snapshot_before


# --- INV-J: сверка ничего не пишет (ни в happy-path, ни в отказах) ----------


async def test_reconcile_never_writes_even_on_match(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    loaded = await _load_canon(planning_client, auth_headers)
    snapshot_before = await _db_snapshot(planning_sessionmaker)

    response = await planning_client.post(
        RECONCILE_URL,
        files=_upload(annual_fixture_canon_cells()),
        data={"load_batch_id": str(loaded["load_batch_id"])},
        headers=auth_headers,
    )

    assert response.status_code == 200
    assert await _db_snapshot(planning_sessionmaker) == snapshot_before


async def test_reconcile_never_writes_on_discrepancies(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    loaded = await _load_canon(planning_client, auth_headers)
    snapshot_before = await _db_snapshot(planning_sessionmaker)

    distorted_cells = annual_fixture_canon_cells()
    distorted_cells["D4"] = 500

    response = await planning_client.post(
        RECONCILE_URL,
        files=_upload(distorted_cells),
        data={"load_batch_id": str(loaded["load_batch_id"])},
        headers=auth_headers,
    )

    assert response.status_code == 200
    assert response.json()["status"] == "discrepancies_found"
    assert await _db_snapshot(planning_sessionmaker) == snapshot_before

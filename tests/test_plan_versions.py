"""Запись версии плана из экрана (Э2-2, окно 027, REQ-1…REQ-5).

POST /planning/versions: свёртка сервером от операндов (слепок-основа + базис +
набор declared-батчей), две части (план заказов — реальные коды направлений; план
выпуска — сентинел «Итого»), заголовок plan_version (статус/identity/комментарий),
снимок сверки балансов. Идемпотентность по client_ref (повтор — 200 с той же
версией; тот же ключ с другим телом — 409), свежесть операндов — 409 stale_basis
с fresh_operands (переиспользование логики declared-inputs).

Расчёт фикстуры (руками, см. `FIXTURE` в докстрингах тестов):
  ЗУ/остатки/запуск/брак — слепок; ПП — строки базиса 100; КМ — батч корректировки;
  перенос — батч переноса. Отрицательный ПланНовый у (Розница, 00002) — перезаказ
  честно, без клиппинга (ФД §4): ЗУ(12)=10 без ПП вливается в M1 (формула M0+M1).
"""
from __future__ import annotations

import json
import uuid
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.capture.models import GRAIN_DETAIL, GRAIN_SUMMARY
from db.models import (
    CaptureBatch,
    CaptureRow,
    DeclaredInputRow,
    LoadBatch,
    PlanBalanceSnapshot,
    PlanOutputFact,
    PlanVersion,
    PlanVersionInput,
    ScrapRate,
)
from tests.fixtures_capture import gzip_bytes, make_meta, make_row, rows_to_csv, upload_files

VERSIONS_URL = "/api/v1/fin-plan/planning/versions"
CAPTURE_LOAD_URL = "/api/v1/fin-plan/capture/load"
DECLARED_LOAD_URL = "/api/v1/fin-plan/declared-inputs/load"
VITRINE_URL = "/api/v1/fin-plan/planning/release-plan"

#: 033/REQ-4: as_of ВНУТРИ окна — 2026-12 закрыт, 2027-01 = месяц as_of (брак =
#: max(факт, фактЗапуск × %); справочника % в мире нет → 0% → брак = факт), 2027-02
#: будущий (брак = 0). Факты запуска/брака мира живут в 2027-01 — как в бою.
NEW_AS_OF = datetime(2027, 1, 15, 9, 0, 0)


def _row(
    *, period: str, channel: str, group: str, name: str, source: str, mass: str
) -> dict[str, str]:
    return {
        "period": period,
        "channel": channel,
        "analytic_group_code": group,
        "analytic_group_name": name,
        "source_code": source,
        "contract_type_d": "0",
        "use_flag": "1",
        "qty_pcs": "1.000",
        "mass_g": mass,
    }


#: Слепок-основа: две группы, все виды операндов формул.
CAPTURE_ROWS: list[dict[str, str]] = [
    _row(period="2026-12-01", channel="ВЭД", group="00001", name="Бриллианты", source="ЗаяУтв", mass="100.000"),
    _row(period="2027-01-01", channel="ВЭД", group="00001", name="Бриллианты", source="ЗаяУтв", mass="50.000"),
    _row(period="2026-12-01", channel="ВЭД", group="00001", name="Бриллианты", source="Остатки", mass="30.000"),
    _row(period="2027-01-01", channel="ВЭД", group="00001", name="Бриллианты", source="ФактПлан", mass="200.000"),
    _row(period="2027-01-01", channel="ВЭД", group="00001", name="Бриллианты", source="ФактБрак", mass="20.000"),
    # Розница/Массовка: ЗУ без ПП — недобор M0, влитие в M1 даёт отрицательный ПланНовый.
    _row(period="2026-12-01", channel="Розн", group="00002", name="Массовка", source="ЗаяУтв", mass="10.000"),
]

#: Базис (батч 100): «План прошлый» с реальными направлениями (план заказов).
BASIS_ROWS: list[tuple[str, str, str, str]] = [
    ("2026-12-01", "ВЭД", "00001", "80.00"),
    ("2027-01-01", "ВЭД", "00001", "60.00"),
    ("2027-02-01", "ВЭД", "00001", "40.00"),
]

#: Расчёт фикстуры (свёртка сервера): months [12, 01, 02], locks [F, T, T],
#: ost_assign = 01. Строка (ВЭД,00001): ez = [0, 0, 40], pn = [100, 50, 40];
#: (Розница,00002): ez = [0, -10, 0], pn = [10, -10, 0]. Группа 00001: pv = [-, 185, 65]
#: (185 = 180 + 30(ост) − 25(перенос)); группа 00002: pv = [-, -10] (02 без операндов).
EXPECTED_ORDERS: dict[tuple[str, str, str], str] = {
    ("ВЭД", "00001", "2026-12-01"): "100.00",
    ("ВЭД", "00001", "2027-01-01"): "50.00",
    ("ВЭД", "00001", "2027-02-01"): "40.00",
    ("Розница", "00002", "2026-12-01"): "10.00",
    ("Розница", "00002", "2027-01-01"): "-10.00",
}
EXPECTED_OUTPUT: dict[tuple[str, str], str] = {
    ("00001", "2027-01-01"): "185.00",
    ("00001", "2027-02-01"): "65.00",
    ("00002", "2027-01-01"): "-10.00",
}

#: Снимок сверки (золото-группы, месяцы со 2-го): (месяц, группа) → (Δo, Δv, div).
EXPECTED_BALANCES: dict[tuple[str, str], tuple[str, str, str]] = {
    ("2027-01-01", "00001"): ("-50.00", "185.00", "-235.00"),
    ("2027-02-01", "00001"): ("-10.00", "-120.00", "110.00"),
    ("2027-01-01", "00002"): ("-20.00", "-10.00", "-10.00"),
    ("2027-02-01", "00002"): ("10.00", "10.00", "0.00"),
}


async def _publish(
    client, headers, rows: list[dict[str, str]], *, as_of: datetime = NEW_AS_OF
) -> int:
    # fingerprint уникален на каждый слепок: отпечаток — контроль повторной загрузки
    # ТЕХ ЖЕ данных (дубль с другой контрольной суммой — 409 checksum_conflict), а не
    # «один слепок на тест»; (as_of, grain) двух разных слепков тоже обязаны
    # различаться — иначе 409 fingerprint_conflict.
    meta = make_meta(rows, GRAIN_SUMMARY, as_of=as_of, fingerprint=uuid.uuid4().hex * 2)
    rows_gz = gzip_bytes(rows_to_csv(rows, GRAIN_SUMMARY))
    response = await client.post(
        CAPTURE_LOAD_URL, headers=headers, files=upload_files(
            __import__("json").dumps(meta, ensure_ascii=False), rows_gz
        )
    )
    assert response.status_code == 201, response.text
    return response.json()["capture_id"]


async def _seed_file_basis_100(session, capture_id: int) -> None:
    """Файловый базис 100 (заголовка версии нет): строки «План прошлый» BASIS_ROWS."""
    session.add(
        LoadBatch(
            id=100,
            loaded_at=datetime(2026, 11, 1, 8, 0),
            loaded_by="op@karatov.co",
            source_file="basis.xlsx",
            param_year=2027,
            param_plan_kind="Оперативный",
            as_of=date(2026, 11, 1),
            row_count=len(BASIS_ROWS),
            status="succeeded",
            capture_id=capture_id,
        )
    )
    session.add_all(
        PlanOutputFact(
            load_batch_id=100,
            period=date.fromisoformat(period),
            indicator_code="План выпуска",
            plan_kind_code="Оперативный",
            direction_code=direction,
            analytic_group_code=group,
            contract_type_code="С покупателем",
            mass_g=Decimal(mass),
        )
        for period, direction, group, mass in BASIS_ROWS
    )
    await session.commit()


async def _declare(client, headers, client_ref: str, rows: list[dict]) -> int:
    response = await client.post(
        DECLARED_LOAD_URL, headers=headers, json={"client_ref": client_ref, "rows": rows}
    )
    assert response.status_code == 200, response.text
    return response.json()["batch_id"]


def _declared_row(capture_id: int, **overrides) -> dict:
    values = {
        "period": "2027-01-01",
        "request_period": "2027-01-01",
        "direction_code": "ВЭД",
        "analytic_group_code": "00001",
        "mass_g": "10.000",
        "origin": "manual",
        "capture_id": capture_id,
        "load_batch_id": 100,
        "external_ref": "тест 027: правка",
    }
    values.update(overrides)
    return values


def _body(world: dict, **overrides) -> dict:
    document = {
        "client_ref": "pv-1",
        "capture_id": world["capture_id"],
        "basis_batch_id": 100,
        "parent_batch_id": 100,
        "declared_batch_ids": [world["corr_batch"], world["trf_batch"]],
        "months": ["2026-12-01", "2027-01-01", "2027-02-01"],
        "locks": [False, True, True],
        "ost_assign": "2027-01-01",
        "comment": "первая версия экрана",
    }
    document.update(overrides)
    return document


@pytest.fixture
async def world(planning_client, auth_headers, planning_sessionmaker):
    """Мир записи версии: слепок, базис 100, две declared-пачки (правка + перенос)."""
    capture_id = await _publish(planning_client, auth_headers, CAPTURE_ROWS)
    async with planning_sessionmaker() as session:
        await _seed_file_basis_100(session, capture_id)
    corr_batch = await _declare(
        planning_client, auth_headers, "pv-corr",
        [_declared_row(capture_id, mass_g="10.000")],
    )
    trf_batch = await _declare(
        planning_client, auth_headers, "pv-trf",
        [_declared_row(
            capture_id,
            period="2027-02-01",
            request_period="2027-01-01",
            analytic_group_code="00001",
            mass_g="25.000",
            external_ref="тест 027: перенос",
        )],
    )
    return {
        "capture_id": capture_id,
        "corr_batch": corr_batch,
        "trf_batch": trf_batch,
    }


async def _counts(sessionmaker: async_sessionmaker) -> dict[str, int]:
    async with sessionmaker() as session:
        return {
            name: int(await session.scalar(select(func.count()).select_from(model)) or 0)
            for name, model in (
                ("load_batches", LoadBatch),
                ("plan_rows", PlanOutputFact),
                ("plan_versions", PlanVersion),
                ("inputs", PlanVersionInput),
                ("balances", PlanBalanceSnapshot),
            )
        }


# --- happy path: две части, операнды, снимок сверки, статус «черновик» -------------


async def test_negative_correction_gives_minus_in_rollup(
    world, planning_client, auth_headers, planning_sessionmaker
) -> None:
    """030/П.2: минус-корректировка (period == request_period) принимается и даёт
    минус в свёртке: ЕщеЗаяв(02) = ПП − ЗУ + КМ = 40 − 0 − 15 = 25; ПланНовый = 25;
    ПлановыйВыпуск(00001, 02) = ЕщеЗаяв + С(перенос) = 25 + 25 = 50 («клиент заказал
    меньше», живая приёмка 07.12)."""
    neg_batch = await _declare(
        planning_client,
        auth_headers,
        "pv-neg",
        [
            _declared_row(
                world["capture_id"],
                period="2027-02-01",
                request_period="2027-02-01",
                mass_g="-15.000",
                external_ref="тест 030: минус-корректировка",
            )
        ],
    )
    response = await planning_client.post(
        VERSIONS_URL,
        headers=auth_headers,
        json=_body(
            world,
            client_ref="pv-neg-v",
            declared_batch_ids=[world["corr_batch"], world["trf_batch"], neg_batch],
        ),
    )
    assert response.status_code == 200, response.text
    load_batch_id = response.json()["load_batch_id"]

    async with planning_sessionmaker() as session:
        rows = (
            (
                await session.execute(
                    select(PlanOutputFact).where(PlanOutputFact.load_batch_id == load_batch_id)
                )
            )
            .scalars()
            .all()
        )
    orders = {
        (row.direction_code, row.analytic_group_code, row.period.isoformat()): str(row.mass_g)
        for row in rows
        if row.direction_code != "Итого"
    }
    output = {
        (row.analytic_group_code, row.period.isoformat()): str(row.mass_g)
        for row in rows
        if row.direction_code == "Итого"
    }
    # Отличие от EXPECTED_ORDERS/EXPECTED_OUTPUT — ТОЛЬКО февраль (ВЭД,00001):
    # 40 − 15 = 25 (заказы) и 65 − 15 = 50 (выпуск). Прочие числа — как в мире.
    assert orders == {
        **EXPECTED_ORDERS,
        ("ВЭД", "00001", "2027-02-01"): "25.00",
    }
    assert output == {
        **EXPECTED_OUTPUT,
        ("00001", "2027-02-01"): "50.00",
    }


async def test_requires_authorization(planning_client, world) -> None:
    response = await planning_client.post(
        VERSIONS_URL, json=_body(world, client_ref="pv-auth")
    )
    assert response.status_code == 401


async def test_create_writes_both_parts_and_snapshot(
    world, planning_client, auth_headers, planning_sessionmaker
) -> None:
    """Happy-path: план заказов + план выпуска + заголовок + набор входов + снимок."""
    response = await planning_client.post(
        VERSIONS_URL, headers=auth_headers, json=_body(world)
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["created"] is True
    assert body["status"] == "draft"
    assert body["row_count_orders"] == len(EXPECTED_ORDERS)
    assert body["row_count_output"] == len(EXPECTED_OUTPUT)
    assert body["plan_identity"]
    assert body["created_by"] == "user@karatov.co"
    version_id = body["version_id"]
    load_batch_id = body["load_batch_id"]

    async with planning_sessionmaker() as session:
        version = (
            (await session.execute(select(PlanVersion).where(PlanVersion.id == version_id)))
            .scalar_one()
        )
        assert version.client_ref == "pv-1"
        assert version.capture_id == world["capture_id"]
        assert version.basis_batch_id == 100
        assert version.status == "draft"
        assert version.comment == "первая версия экрана"
        assert version.load_batch_id == load_batch_id

        # Журнал: экранная запись — с сентинелом источника и привязкой слепка (F18).
        batch = (
            (await session.execute(select(LoadBatch).where(LoadBatch.id == load_batch_id)))
            .scalar_one()
        )
        assert batch.source_file == "screen"
        assert batch.capture_id == world["capture_id"]
        assert batch.param_plan_kind == "Оперативный"
        assert batch.param_year == 2026
        assert batch.status == "succeeded"
        assert batch.row_count == len(EXPECTED_ORDERS) + len(EXPECTED_OUTPUT)

        # Набор входов версии — оба батча.
        inputs = set(
            (
                await session.execute(
                    select(PlanVersionInput.declared_batch_id).where(
                        PlanVersionInput.version_id == version_id
                    )
                )
            ).scalars()
        )
        assert inputs == {world["corr_batch"], world["trf_batch"]}

        # План заказов: реальные коды направлений (pn по расчёту фикстуры).
        rows = (
            (
                await session.execute(
                    select(PlanOutputFact).where(PlanOutputFact.load_batch_id == load_batch_id)
                )
            )
            .scalars()
            .all()
        )
        orders = {
            (row.direction_code, row.analytic_group_code, row.period.isoformat()): str(
                row.mass_g
            )
            for row in rows
            if row.direction_code != "Итого"
        }
        output = {
            (row.analytic_group_code, row.period.isoformat()): str(row.mass_g)
            for row in rows
            if row.direction_code == "Итого"
        }
        assert orders == EXPECTED_ORDERS
        assert output == EXPECTED_OUTPUT
        assert all(row.indicator_code == "План выпуска" for row in rows)

        # Снимок сверки: месяц × золото-группа × Δ × расхождение, статус «open».
        balances = (
            (
                await session.execute(
                    select(PlanBalanceSnapshot).where(
                        PlanBalanceSnapshot.version_id == version_id
                    )
                )
            )
            .scalars()
            .all()
        )
        assert {
            (snap.period.isoformat(), snap.analytic_group_code): (
                str(snap.delta_orders), str(snap.delta_output), str(snap.divergence)
            )
            for snap in balances
        } == EXPECTED_BALANCES
        assert all(snap.disposition_status == "open" for snap in balances)


# --- 033/REQ-3: справочник «% планового брака» в операндах ------------------------


async def _output_and_balances(
    planning_client, planning_sessionmaker, headers: dict, body: dict
) -> tuple[dict, dict]:
    """Выпуск (сентинел «Итого») и снимок сверки записанной версии — сопоставимый вид."""
    response = await planning_client.post(VERSIONS_URL, headers=headers, json=body)
    assert response.status_code == 200, response.text
    load_batch_id = response.json()["load_batch_id"]
    async with planning_sessionmaker() as session:
        rows = (
            (
                await session.execute(
                    select(PlanOutputFact).where(PlanOutputFact.load_batch_id == load_batch_id)
                )
            )
            .scalars()
            .all()
        )
        version_id = (
            await session.execute(
                select(PlanVersion.id).where(PlanVersion.load_batch_id == load_batch_id)
            )
        ).scalar_one()
        balances = (
            (
                await session.execute(
                    select(PlanBalanceSnapshot).where(
                        PlanBalanceSnapshot.version_id == version_id
                    )
                )
            )
            .scalars()
            .all()
        )
    output = {
        (row.analytic_group_code, row.period.isoformat()): str(row.mass_g)
        for row in rows
        if row.direction_code == "Итого"
    }
    balance_view = {
        (snap.period.isoformat(), snap.analytic_group_code): (
            str(snap.delta_orders), str(snap.delta_output), str(snap.divergence)
        )
        for snap in balances
    }
    return output, balance_view


async def test_scrap_rate_feeds_working_brak_and_absence_is_zero(
    world, planning_client, auth_headers, planning_sessionmaker
) -> None:
    """033/REQ-3: справочник «% планового брака» читается `load_operands` →
    операнды свёртки. Без записи — 0% (NULL-политика): рабочее значение брака
    = факт, числа как в happy path. С записью 00001 = 0.15: месяц as_of
    (2027-01) — прогноз = 200 × 0.15 = 30 > факт 20 → рабочее = 30 →
    ПВ(00001, 01) = 170 + 30 − 25 = 175 (было 185); февраль дельт сверки
    перетекает: d2 = 65 − 175 = −110 (было −120). Группа 00002 без записи —
    не тронута; закрытый/будущий месяцы брака не несут (дек 12 закрыт, факт
    там отсутствует; 02 будущий — 0 в обоих мирах)."""
    without, balances_without = await _output_and_balances(
        planning_client, planning_sessionmaker, auth_headers,
        _body(world, client_ref="pv-scrap-0"),
    )
    assert without == EXPECTED_OUTPUT
    assert balances_without == EXPECTED_BALANCES
    # Снимок экрана несёт тот же справочник, что load_operands (review к.1,
    # must_fix: ставки не доходили до фронта — «экран = запись»): пуст — {}.
    screen = await planning_client.get(VITRINE_URL, headers=auth_headers)
    assert screen.status_code == 200, screen.text
    assert screen.json()["scrap_rates"] == {}

    async with planning_sessionmaker() as session:
        session.add(ScrapRate(analytic_group_code="00001", rate=Decimal("0.15")))
        await session.commit()

    with_rate, balances_with = await _output_and_balances(
        planning_client, planning_sessionmaker, auth_headers,
        _body(world, client_ref="pv-scrap-1"),
    )
    assert with_rate == {**EXPECTED_OUTPUT, ("00001", "2027-01-01"): "175.00"}
    assert balances_with == {
        **EXPECTED_BALANCES,
        ("2027-01-01", "00001"): ("-50.00", "175.00", "-225.00"),
        ("2027-02-01", "00001"): ("-10.00", "-110.00", "100.00"),
    }
    # В снимке — код группы → строка Decimal (фронт читает Number(rate)).
    screen = await planning_client.get(VITRINE_URL, headers=auth_headers)
    assert screen.status_code == 200, screen.text
    rate_on_wire = screen.json()["scrap_rates"]["00001"]
    assert isinstance(rate_on_wire, str)
    assert Decimal(rate_on_wire) == Decimal("0.15")


# --- 033/REQ-2: блок basis_repro в ответе release_plan (review к.1, should_fix №2) ---
#
# Ручной расчёт воспроизведения для мира (as_of слепка 2027-01-15; канонические
# замки воспроизведения — открыт только 2027-02; справочника % брака в мире нет):
#   строки ВЭД/00001: ПланНовый = [100, 50, 50]
#     (ЕщеЗаяв(02) = ПП(01) + ПП(02) − ЗУ(01) − ЗУ(02) = 60 + 40 − 50 − 0 = 50);
#   направление ВЭД: дек (0 − 0 + 30 + 0) = 30, янв (200 − 20 + 0 + 0) = 180,
#     фев (0 − 0 + 0 + 50) = 50 → «Расч. выпуск» 260; Σ ПланНовый 200;
#   Розница: ПланНовый = [10, 0, 0] → Σ 10; «Расч. выпуск» 0.
# С корректировкой −15 в феврале (открытый месяц канона): ЕщеЗаяв(02) = 35 →
# ВЭД 245 / 185. Переносы в «Расч. выпуск» не входят (REQ-1).

REPRO_WINDOW = {"start": "2026-12-01", "horizon": 3}
REPRO_FILE_BASIS = {"ВЭД": ("260.00", "200.00"), "Розница": ("0.00", "10.00")}
REPRO_VERSION_BASIS = {"ВЭД": ("245.00", "185.00"), "Розница": ("0.00", "10.00")}


async def _release_plan(
    client,
    headers,
    window: dict | None = None,
    *,
    capture_id: int | None = None,
) -> dict:
    params = dict(window or REPRO_WINDOW)
    if capture_id is not None:
        params["capture_id"] = capture_id
    response = await client.get(VITRINE_URL, params=params, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _repro_as_dict(block) -> dict[str, tuple[str, str]]:
    return {row["direction_code"]: (row["pv"], row["pn"]) for row in (block or [])}


def _repro_pairs_as_dict(block) -> dict[tuple[str, str], tuple[str, str]]:
    return {
        (row["direction_code"], row["analytic_group_code"]): (row["pv"], row["pn"])
        for row in (block or [])
    }


def _basis_direction_total(body: dict, direction: str, period: str | None = None) -> Decimal:
    """Σ строк basis_plan направления (при `period` — только этого месяца)."""
    return sum(
        (
            Decimal(row["mass_g"])
            for row in body["basis_plan"]
            if row["direction_code"] == direction and (period is None or row["period"] == period)
        ),
        Decimal(0),
    )


async def test_basis_repro_file_basis_without_version_header(
    world, planning_client, auth_headers
) -> None:
    """A. Файловый базис 100 (заголовка версии нет): воспроизведение — от слепка
    базиса БЕЗ declared-входов; «план прошлый» воспроизведения — его собственные
    строки (файл и есть план)."""
    body = await _release_plan(planning_client, auth_headers)
    assert body["basis"]["selected"]["load_batch_id"] == 100
    assert _repro_as_dict(body["basis_repro"]) == REPRO_FILE_BASIS


async def test_basis_repro_version_with_declared_inputs_after_approve(
    world, planning_client, auth_headers
) -> None:
    """B. Согласованная версия с declared-входами становится базисом (035/П.1):
    воспроизведение читает ЕЁ входы — корректировка −15 в феврале меняет
    ЕщеЗаяв(02) 50 → 35. До согласования дефолт — файловый базис 100: входы
    версии — не входы его базиса, числа как в A."""
    neg_batch = await _declare(
        planning_client, auth_headers, "pv-repro-neg",
        [_declared_row(
            world["capture_id"], period="2027-02-01", request_period="2027-02-01",
            mass_g="-15.000", external_ref="тест 033: воспроизведение базиса",
        )],
    )
    created = await planning_client.post(
        VERSIONS_URL, headers=auth_headers,
        json=_body(world, client_ref="pv-repro-v1",
                   declared_batch_ids=[world["corr_batch"], world["trf_batch"], neg_batch]),
    )
    assert created.status_code == 200, created.text
    version_id = created.json()["version_id"]

    body = await _release_plan(planning_client, auth_headers)
    assert body["basis"]["selected"]["load_batch_id"] == 100
    assert _repro_as_dict(body["basis_repro"]) == REPRO_FILE_BASIS

    approved = await planning_client.post(
        f"{VERSIONS_URL}/{version_id}/approve", headers=auth_headers
    )
    assert approved.status_code == 200, approved.text
    body = await _release_plan(planning_client, auth_headers)
    assert body["basis"]["selected"]["load_batch_id"] != 100
    assert _repro_as_dict(body["basis_repro"]) == REPRO_VERSION_BASIS


async def test_basis_repro_degrades_to_null_when_basis_operands_dead(
    world, planning_client, auth_headers, planning_sessionmaker
) -> None:
    """C. Деградация: строки слепка базиса скрыты очисткой → операнд мёртв
    (`load_capture` отклоняет по rows_purged_at), блок null, а снимок жив:
    200, слепок и плановые строки базиса на месте, Δ на экране — «—»."""
    async with planning_sessionmaker() as session:
        batch = (
            await session.execute(
                select(CaptureBatch).where(CaptureBatch.capture_id == world["capture_id"])
            )
        ).scalar_one()
        batch.rows_purged_at = datetime(2027, 2, 1, 0, 0)
        await session.commit()

    body = await _release_plan(planning_client, auth_headers)
    assert body["snapshot"]["capture_id"] == world["capture_id"]
    assert body["basis_plan"], "базис жив — блок обязан был попытаться собраться"
    assert body["basis_repro"] is None


# --- 038/REQ-4 (П.4): окно воспроизведения — канон; 038/REQ-1+REQ-2 (П.1, П.2) -------
#
# Сцена D/D2: версия из файлового базиса 100 записана с КАНОНИЧЕСКИМИ замками
# (as_of слепка 2027-01-15 → открыт только 2027-02): строки ВЭД/00001 —
# ПланНовый [100, 50, 50] (ЕщеЗаяв(02) = 60 + 40 − 50 − 0 = 50), Розница/00002 —
# [10, 0, 0]; после согласования версия — базис. Её воспроизведение: тот же
# слепок, базис записи 100, входов нет → ПланНовый те же [100, 50, 50] и
# «Расч. выпуск» ВЭД = 30 (дек, остатки) + 180 (янв) + 50 (фев) = 260.
#   полное окно дек–фев → (260, 200); дек–янв → (210, 150); фев–мар → (50, 50).
# До фикса окно фев–мар (первый месяц окна = M1, января в окне нет) теряло
# влитие недобора января (60 − 50 = 10): ЕщеЗаяв(02) = 40 − 0 = 40 → (40, 40).

#: Версия с каноническими замками: как её записал бы экран «сейчас» (as_of янв).
CANON_VERSION = {
    "client_ref": "pv-repro-canon",
    "declared_batch_ids": [],
    "locks": [False, False, True],
    "ost_assign": "2027-02-01",
}
REPRO_CANON_FULL = {"ВЭД": ("260.00", "200.00"), "Розница": ("0.00", "10.00")}
REPRO_CANON_HEAD = {"ВЭД": ("210.00", "150.00"), "Розница": ("0.00", "10.00")}
REPRO_CANON_TAIL = {"ВЭД": ("50.00", "50.00")}


async def _record_canon_version_and_approve(
    planning_client, auth_headers, world: dict, *, client_ref: str
) -> int:
    """Записать версию с каноническими замками (без входов) и согласовать её:
    после этого она — базис по умолчанию, её воспроизведение читает release-plan."""
    created = await planning_client.post(
        VERSIONS_URL, headers=auth_headers,
        json=_body(world, **{**CANON_VERSION, "client_ref": client_ref}),
    )
    assert created.status_code == 200, created.text
    version_id = created.json()["version_id"]
    approved = await planning_client.post(
        f"{VERSIONS_URL}/{version_id}/approve", headers=auth_headers
    )
    assert approved.status_code == 200, approved.text
    return version_id


async def test_basis_repro_window_invariant_to_window_start(
    world, planning_client, auth_headers
) -> None:
    """D (038/REQ-4, диагностика 033 §A/§C): воспроизведение не зависит от начала
    окна. Окно фев–мар (первый месяц = первый открытый, M0 вне окна) даёт тот же
    итог, что полное окно минус выпавшие месяцы; на чистом листе Σ строк базиса
    за фев = ПланНовый воспроизведения (Δзак = 0)."""
    await _record_canon_version_and_approve(
        planning_client, auth_headers, world, client_ref="pv-repro-m1"
    )

    full = await _release_plan(planning_client, auth_headers, {"start": "2026-12-01", "horizon": 3})
    assert full["basis"]["selected"]["load_batch_id"] != 100, "согласованная версия — базис"
    assert _repro_as_dict(full["basis_repro"]) == REPRO_CANON_FULL
    head = await _release_plan(planning_client, auth_headers, {"start": "2026-12-01", "horizon": 2})
    assert _repro_as_dict(head["basis_repro"]) == REPRO_CANON_HEAD

    tail = await _release_plan(planning_client, auth_headers, {"start": "2027-02-01", "horizon": 2})
    assert tail["window"] == ["2027-02-01", "2027-03-01"]
    assert _repro_as_dict(tail["basis_repro"]) == REPRO_CANON_TAIL
    # Δ в окне без первого месяца = Δ полного окна минус выпавшие месяцы.
    full_pv, full_pn = (Decimal(v) for v in _repro_as_dict(full["basis_repro"])["ВЭД"])
    head_pv, head_pn = (Decimal(v) for v in _repro_as_dict(head["basis_repro"])["ВЭД"])
    tail_pv, tail_pn = (Decimal(v) for v in _repro_as_dict(tail["basis_repro"])["ВЭД"])
    assert (tail_pv, tail_pn) == (full_pv - head_pv, full_pn - head_pn)
    # Чистый лист: Σ «План прошлый» (строки версии) за фев = ПланНовый репро → Δзак = 0.
    assert _basis_direction_total(tail, "ВЭД") == tail_pn == Decimal("50.00")


async def test_basis_repro_invariant_to_screen_capture(
    world, planning_client, auth_headers
) -> None:
    """D2 (038/REQ-4): базис записан на слепке S1, экран читает ДРУГОЙ слепок S2
    (факт запуска января 220 вместо 200). Воспроизведение идёт от операндов
    записи — числа те же, что на S1, в любом окне; итог окна без первого месяца
    = итог полного окна минус выпавшие месяцы (недобор января не появляется)."""
    await _record_canon_version_and_approve(
        planning_client, auth_headers, world, client_ref="pv-repro-d2"
    )
    other_rows = [
        {**row, "mass_g": "220.000"}
        if row["period"] == "2027-01-01" and row["source_code"] == "ФактПлан"
        else row
        for row in CAPTURE_ROWS
    ]
    capture_s2 = await _publish(
        planning_client, auth_headers, other_rows, as_of=datetime(2027, 1, 20, 9, 0)
    )

    full = await _release_plan(
        planning_client, auth_headers, {"start": "2026-12-01", "horizon": 3},
        capture_id=capture_s2,
    )
    assert full["snapshot"]["capture_id"] == capture_s2
    # Экран действительно на другом слепке: факт запуска января здесь 220
    # (факты несут ИМЯ витрины: канал «ВЭД» → «Клиенты ВЭД»).
    assert any(
        Decimal(item["mass_g"]) == Decimal("220.000")
        and item["source_code"] == "ФактПлан"
        and item["direction"] == "Клиенты ВЭД"
        for item in full["facts"]
    )
    # Воспроизведение — от слепка записи (там запуск 200): (260, 200), не (280, 200).
    assert _repro_as_dict(full["basis_repro"]) == REPRO_CANON_FULL
    head = await _release_plan(
        planning_client, auth_headers, {"start": "2026-12-01", "horizon": 2},
        capture_id=capture_s2,
    )
    tail = await _release_plan(
        planning_client, auth_headers, {"start": "2027-02-01", "horizon": 2},
        capture_id=capture_s2,
    )
    assert _repro_as_dict(tail["basis_repro"]) == REPRO_CANON_TAIL
    full_pv, full_pn = (Decimal(v) for v in _repro_as_dict(full["basis_repro"])["ВЭД"])
    head_pv, head_pn = (Decimal(v) for v in _repro_as_dict(head["basis_repro"])["ВЭД"])
    tail_pv, tail_pn = (Decimal(v) for v in _repro_as_dict(tail["basis_repro"])["ВЭД"])
    assert (tail_pv, tail_pn) == (full_pv - head_pv, full_pn - head_pn)
    # Чистый лист на другом слепке: Σ строк базиса за фев = ПланНовый репро → Δзак = 0.
    assert _basis_direction_total(tail, "ВЭД") == tail_pn


@pytest.fixture
async def world_silver(planning_client, auth_headers, planning_sessionmaker):
    """Мир с серебро-группой (00006 «Серебро»): ВЭД × 00006 — заявки 5 и запуск 10
    в январе; остальное — CAPTURE_ROWS."""
    silver_rows = [
        _row(period="2027-01-01", channel="ВЭД", group="00006", name="Серебро",
             source="ЗаяУтв", mass="5.000"),
        _row(period="2027-01-01", channel="ВЭД", group="00006", name="Серебро",
             source="ФактПлан", mass="10.000"),
    ]
    capture_id = await _publish(planning_client, auth_headers, [*CAPTURE_ROWS, *silver_rows])
    async with planning_sessionmaker() as session:
        await _seed_file_basis_100(session, capture_id)
    return {"capture_id": capture_id}


async def test_basis_repro_pairs_and_gold_only_total(
    world_silver, planning_client, auth_headers
) -> None:
    """E1 (038/REQ-1+REQ-2, П.1+П.2): разрез пар «направление × группа» и итог
    направления только по золоту. Серебро-пара ВЭД × 00006: запуск января 10,
    заявки января 5 без плана; январь (месяц as_of) закрыт, недобор вливается
    в февраль — ЕщеЗаяв(02) = −5. У серебра «Расч. выпуск» 10 − 5 = 5,
    Σ ПланНовый 5 − 5 = 0. В разрезе пара есть, в итог направления не входит."""
    body = await _release_plan(planning_client, auth_headers)
    # До П.2 итог шёл по всем парам: (265, 200); после — только золото.
    assert _repro_as_dict(body["basis_repro"]) == REPRO_CANON_FULL
    pairs = _repro_pairs_as_dict(body["basis_repro_pairs"])
    assert pairs == {
        ("ВЭД", "00001"): ("260.00", "200.00"),
        ("ВЭД", "00006"): ("5.00", "0.00"),
        ("Розница", "00002"): ("0.00", "10.00"),
    }
    # Сумма ЗОЛОТЫХ пар = итогу направления; 00006 «Серебро» — вне итога.
    silver = {group for (direction, group) in pairs if direction == "ВЭД"} - {"00001"}
    assert silver == {"00006"}
    for direction, (pv, pn) in _repro_as_dict(body["basis_repro"]).items():
        gold_pairs = [v for (d, g), v in pairs.items() if d == direction and g not in silver]
        assert Decimal(pv) == sum((Decimal(v[0]) for v in gold_pairs), Decimal(0)), direction
        assert Decimal(pn) == sum((Decimal(v[1]) for v in gold_pairs), Decimal(0)), direction
    # Серебро — в разрезе (слагаемое справочной строки «в т.ч. серебро»).
    all_ved = [v for (d, _g), v in pairs.items() if d == "ВЭД"]
    assert sum((Decimal(v[0]) for v in all_ved), Decimal(0)) == Decimal("265.00")
    assert sum((Decimal(v[1]) for v in all_ved), Decimal(0)) == Decimal("200.00")


# --- идемпотентность и конфликт --------------------------------------------------------


async def test_idempotent_repeat_returns_same_version(
    world, planning_client, auth_headers, planning_sessionmaker
) -> None:
    """Повтор того же client_ref и тела → 200 с той же версией, дублей нет."""
    first = await planning_client.post(
        VERSIONS_URL, headers=auth_headers, json=_body(world)
    )
    assert first.status_code == 200, first.text
    counts = await _counts(planning_sessionmaker)

    repeat = await planning_client.post(
        VERSIONS_URL, headers=auth_headers, json=_body(world)
    )
    assert repeat.status_code == 200, repeat.text
    assert repeat.json()["created"] is False
    assert repeat.json()["version_id"] == first.json()["version_id"]
    assert repeat.json()["plan_identity"] == first.json()["plan_identity"]
    assert await _counts(planning_sessionmaker) == counts


async def test_same_client_ref_different_body_conflicts(
    world, planning_client, auth_headers, planning_sessionmaker
) -> None:
    """Тот же client_ref с другим телом → 409 client_ref_conflict, дублей нет."""
    first = await planning_client.post(
        VERSIONS_URL, headers=auth_headers, json=_body(world)
    )
    assert first.status_code == 200, first.text
    counts = await _counts(planning_sessionmaker)

    conflict = await planning_client.post(
        VERSIONS_URL, headers=auth_headers, json=_body(world, comment="другой комментарий")
    )
    assert conflict.status_code == 409, conflict.text
    detail = conflict.json()["detail"]
    assert detail["code"] == "client_ref_conflict"
    assert await _counts(planning_sessionmaker) == counts


# --- свежесть операндов (409 stale_basis с fresh_operands) -----------------------------


async def test_stale_capture_409(
    world, planning_client, auth_headers, planning_sessionmaker
) -> None:
    """Свежий слепок того же зерна → 409 stale_basis с fresh_operands.capture."""
    fresh = await _publish(
        planning_client, auth_headers,
        [_row(period="2027-01-01", channel="ВЭД", group="00001", name="Бриллианты",
              source="ЗаяУтв", mass="1.000")],
        as_of=datetime(2027, 1, 16, 9, 0, 0),
    )
    response = await planning_client.post(
        VERSIONS_URL, headers=auth_headers, json=_body(world)
    )
    assert response.status_code == 409, response.text
    detail = response.json()["detail"]
    assert detail["code"] == "stale_basis"
    fresh_capture = detail["fresh_operands"]["capture"]
    assert fresh_capture["capture_id"] == fresh
    async with planning_sessionmaker() as session:
        assert (
            await session.scalar(select(func.count()).select_from(PlanVersion)) or 0
        ) == 0


async def test_write_from_nonlatest_version_passes(
    world, planning_client, auth_headers, planning_sessionmaker
) -> None:
    """036/П.1 (REQ-1): запись от НЕ-последней версии оси — БЕЗ 409.

Живой кейс 16.12 (№27): выбранная не-последняя версия объявлялась «устаревшей
основой» (фильтр год+вид без цепочки — find_fresher_load_batch) → 409 → экран
молча подменял выбранную на голову оси. Решение В1: свежесть записи — только
ось слепка; родитель 100 при свежей версии 101 той же оси — запись проходит,
созданная версия несёт родителя 100 (родитель = выбранной)."""
    async with planning_sessionmaker() as session:
        session.add(
            LoadBatch(
                id=101,
                loaded_at=datetime(2026, 11, 25, 8, 0),
                loaded_by="op@karatov.co",
                source_file="fresh.xlsx",
                param_year=2027,
                param_plan_kind="Оперативный",
                as_of=date(2026, 11, 25),
                row_count=1,
                status="succeeded",
                capture_id=world["capture_id"],
            )
        )
        await session.commit()

    response = await planning_client.post(
        VERSIONS_URL,
        headers=auth_headers,
        json=_body(world, client_ref="pv-nonlatest", plan_identity="axis-036"),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["created"] is True
    assert body["plan_identity"] == "axis-036"  # identity — цепочки записи
    async with planning_sessionmaker() as session:
        parent = await session.scalar(
            select(PlanVersion.parent_batch_id).where(
                PlanVersion.id == body["version_id"]
            )
        )
        assert parent == 100  # родитель = выбранная версия, не голова оси


async def test_old_basis_with_fresh_parent_writes(
    world, planning_client, auth_headers, planning_sessionmaker
) -> None:
    """034/П.2: охранялся РОДИТЕЛЬ (основа записи), не эталон — выбранный
    руками согласованный базис не обязан быть последней версией оси (живой кейс
    15.12: эталон v26 при свежем v27). Эталон 100 + родитель 101 (свежий) —
    запись проходит без 409. 036/П.1: свежесть родителя снята ВООБЩЕ — тест
    остаётся регрессом «запись со свежим родителем проходит»."""
    async with planning_sessionmaker() as session:
        session.add(
            LoadBatch(
                id=101,
                loaded_at=datetime(2026, 11, 25, 8, 0),
                loaded_by="op@karatov.co",
                source_file="parent.xlsx",
                param_year=2027,
                param_plan_kind="Оперативный",
                as_of=date(2026, 11, 25),
                row_count=1,
                status="succeeded",
                capture_id=world["capture_id"],
            )
        )
        await session.commit()

    response = await planning_client.post(
        VERSIONS_URL,
        headers=auth_headers,
        json=_body(world, client_ref="pv-fresh-parent", parent_batch_id=101),
    )
    assert response.status_code == 200, response.text
    assert response.json()["created"] is True


async def test_rejects_missing_parent(world, planning_client, auth_headers) -> None:
    """Родитель записи — существующая версия плана (валидация на приёме, 422)."""
    response = await planning_client.post(
        VERSIONS_URL, headers=auth_headers, json=_body(world, parent_batch_id=999999)
    )
    assert response.status_code == 422
    assert "версии плана не существует" in response.json()["detail"]


async def test_same_client_ref_different_parent_conflicts(
    world, planning_client, auth_headers
) -> None:
    """Родитель — часть тела: тот же ключ отправки с ДРУГОЙ основой — 409
    client_ref_conflict (не тихая подмена записи поверх другой версии оси)."""
    first = await planning_client.post(
        VERSIONS_URL, headers=auth_headers, json=_body(world, client_ref="pv-parent-1")
    )
    assert first.status_code == 200, first.text

    second = await planning_client.post(
        VERSIONS_URL,
        headers=auth_headers,
        json=_body(world, client_ref="pv-parent-1", parent_batch_id=None),
    )
    assert second.status_code == 409, second.text
    detail = second.json()["detail"]
    assert detail["code"] == "client_ref_conflict"


# --- валидация формы и содержимого (422) -----------------------------------------------


async def test_rejects_missing_capture(
    world, planning_client, auth_headers
) -> None:
    response = await planning_client.post(
        VERSIONS_URL, headers=auth_headers, json=_body(world, capture_id=999999)
    )
    assert response.status_code == 422
    assert "не существует" in response.json()["detail"]


async def test_rejects_missing_basis(
    world, planning_client, auth_headers
) -> None:
    response = await planning_client.post(
        VERSIONS_URL, headers=auth_headers, json=_body(world, basis_batch_id=999999)
    )
    assert response.status_code == 422
    assert "версии плана не существует" in response.json()["detail"]


async def test_rejects_missing_declared_batch(
    world, planning_client, auth_headers
) -> None:
    response = await planning_client.post(
        VERSIONS_URL, headers=auth_headers,
        json=_body(world, declared_batch_ids=[999999]),
    )
    assert response.status_code == 422
    assert "пачки входов не существует" in response.json()["detail"]


async def test_rejects_bad_months_and_locks(
    world, planning_client, auth_headers
) -> None:
    """Месяц не первым днём, разрыв окна, locks не той длины, ost_assign вне окна."""
    cases: list[tuple[dict, str]] = [
        (_body(world, months=["2026-12-15", "2027-01-01"]), "первый день месяца"),
        (_body(world, months=["2026-12-01", "2027-03-01"]), "подряд"),
        (_body(world, locks=[False, True]), "длины месяцев"),
        (_body(world, ost_assign="2027-03-01"), "входить в окно"),
    ]
    for document, expected in cases:
        response = await planning_client.post(
            VERSIONS_URL, headers=auth_headers, json=document
        )
        assert response.status_code == 422, document
        assert expected in response.json()["detail"], document


async def test_rejects_unknown_direction_channel(
    world, planning_client, auth_headers, planning_sessionmaker
) -> None:
    """Канал вне канона PQ не отображается в код направления — reject-don't-map."""
    async with planning_sessionmaker() as session:
        session.add(
            CaptureRow(
                capture_id=world["capture_id"],
                row_no=500,
                grain=GRAIN_SUMMARY,
                period=date(2027, 1, 1),
                channel="НеизвестныйКанал",
                analytic_group_code="00001",
                analytic_group_name="Бриллианты",
                source_code="ЗаяУтв",
                contract_type_d=False,
                use_flag=True,
                qty_pcs=Decimal("1.000"),
                mass_g=Decimal("1.000"),
            )
        )
        await session.commit()
    response = await planning_client.post(
        VERSIONS_URL, headers=auth_headers, json=_body(world, client_ref="pv-chan")
    )
    assert response.status_code == 422
    assert "не отображается в код направления" in response.json()["detail"]


async def test_rejects_unknown_group(
    world, planning_client, auth_headers, planning_sessionmaker
) -> None:
    """Код группы факта вне справочника — FK не даст записи, отказ на приёме."""
    async with planning_sessionmaker() as session:
        session.add(
            CaptureRow(
                capture_id=world["capture_id"],
                row_no=501,
                grain=GRAIN_SUMMARY,
                period=date(2027, 1, 1),
                channel="ВЭД",
                analytic_group_code="99501",
                analytic_group_name="Без словаря",
                source_code="ЗаяУтв",
                contract_type_d=False,
                use_flag=True,
                qty_pcs=Decimal("1.000"),
                mass_g=Decimal("1.000"),
            )
        )
        await session.commit()
    response = await planning_client.post(
        VERSIONS_URL, headers=auth_headers, json=_body(world, client_ref="pv-grp")
    )
    assert response.status_code == 422
    assert "группы не найдены" in response.json()["detail"]


async def test_ost_zaya_utv_is_launch_minus_brak(
    planning_client, auth_headers, planning_sessionmaker
) -> None:
    """031/П.1 (REQ-1): столбец «ЗяУтв» направлений «Остатки…» = ΣФактПлан −
    ΣФактБрак той же клетки — «точно как в запросе» (PQ А3,
    specs/023-e2-design/sources/PowerQuery.txt:21-27). Строки заявок «ЗаяУтв»
    (вид регистра; «ЗяУтв» — метка столбца из брифа, в PQ такого вида нет)
    этих направлений НЕ читаются — ни в столбец, ни строками; прочие
    направления — Σ заявок как раньше."""
    capture_id = await _publish(
        planning_client,
        auth_headers,
        [
            # Заявки «ЗаяУтв» направлений «Остатки…» не читаются: 99/55 — нигде.
            _row(period="2026-12-01", channel="Выст", group="00001", name="Бриллианты", source="ЗаяУтв", mass="99.000"),
            _row(period="2026-12-01", channel="ОСП", group="00005", name="Цепи", source="ЗаяУтв", mass="55.000"),
            # «Остатки Выст» (028/П.2: код «Выставка», был «ОСП»): ЗяУтв = запуск − брак = 40 − 10.
            _row(period="2026-12-01", channel="Выст", group="00001", name="Бриллианты", source="ФактПлан", mass="40.000"),
            _row(period="2026-12-01", channel="Выст", group="00001", name="Бриллианты", source="ФактБрак", mass="10.000"),
            # «Остатки ОСП» (код «ОПТ остатки»): ЗяУтв = 25 − 0; пара строки
            # создаётся одним запуском — заявки у направления нет вовсе.
            _row(period="2026-12-01", channel="ОСП", group="00005", name="Цепи", source="ФактПлан", mass="25.000"),
            # Прочее направление — без изменений: ЗяУтв = Σ заявок = 100.
            _row(period="2026-12-01", channel="ВЭД", group="00001", name="Бриллианты", source="ЗаяУтв", mass="100.000"),
        ],
    )
    response = await planning_client.post(
        VERSIONS_URL,
        headers=auth_headers,
        json={
            "client_ref": "pv-ost-1",
            "capture_id": capture_id,
            "basis_batch_id": None,
            "declared_batch_ids": [],
            "months": ["2026-12-01", "2027-01-01"],
            "locks": [False, True],
            "ost_assign": "2027-01-01",
            "comment": "031/П.1: ЗяУтв Остатков = запуск − брак",
        },
    )
    assert response.status_code == 200, response.text
    rows = await _version_rows(planning_sessionmaker, response.json()["load_batch_id"])
    orders = {(d, g, p): m for d, g, p, m in rows if d != "Итого"}
    output = {(g, p): m for d, g, p, m in rows if d == "Итого"}
    # Декабрь закрыт: ПланНовый = ЗяУтв + ЕщеЗаяв(0). Январь (M1) без своих
    #    операндов несёт влитие недобора −ЗУ(12) — формулы стр. 1 работают от
    #    НОВОГО значения столбца (ЗяУтв Остатков): −30/−25/−100.
    assert orders == {
        ("Выставка", "00001", "2026-12-01"): "30.00",
        ("Выставка", "00001", "2027-01-01"): "-30.00",
        ("ОПТ остатки", "00005", "2026-12-01"): "25.00",
        ("ОПТ остатки", "00005", "2027-01-01"): "-25.00",
        ("ВЭД", "00001", "2026-12-01"): "100.00",
        ("ВЭД", "00001", "2027-01-01"): "-100.00",
    }
    # План выпуска: запуск − брак по группам + ЕщеЗаяв (влитие января).
    assert output == {
        ("00001", "2026-12-01"): "30.00",
        ("00001", "2027-01-01"): "-130.00",
        ("00005", "2026-12-01"): "25.00",
        ("00005", "2027-01-01"): "-25.00",
    }
    # Заявки «ЗаяУтв» направлений «Остатки…» не читаются: их массы — нигде.
    assert "99.00" not in orders.values() and "99.00" not in output.values()
    assert "55.00" not in orders.values() and "55.00" not in output.values()


async def test_hidden_groups_pass_and_silver_not_in_balances(
    planning_client, auth_headers, planning_sessionmaker
) -> None:
    """031/П.4 (REQ-4, перенос П.1 брифа 028; живой кейс 54): скрытые группы
    00000/00008/00009 — не операнды записи: слепок с сентинел-строками (кейс 54:
    6 строк 00000) записывается БЕЗ 422 «группы не найдены» (блокер «Сохранить»),
    строки не попадают в итоги и снимок. Золото-группы задаёт сервер по metal_of
    имени справочника: серебро (00007 «Серебро цепи») в план выпуска
    записывается, в balances снимка сверки НЕ входит; золото (00001) — входит."""
    rows: list[dict[str, str]] = [
        # Живой кейс 54: 6 сентинел-строк группы 00000 — фильтр ДО reject-проверки.
        *(
            _row(period="2026-12-01", channel="ВЭД", group="00000", name="Итого", source="ЗаяУтв", mass="1.000")
            for _ in range(6)
        ),
        _row(period="2026-12-01", channel="ВЭД", group="00008", name="_Комплектующие", source="ЗаяУтв", mass="7.000"),
        _row(period="2026-12-01", channel="ВЭД", group="00009", name="Услуги", source="ЗаяУтв", mass="8.000"),
        # Золото 00001 «Бриллианты»: ЗУ(12) + zap/brak(01); серебро 00007: zap(01).
        _row(period="2026-12-01", channel="ВЭД", group="00001", name="Бриллианты", source="ЗаяУтв", mass="50.000"),
        _row(period="2027-01-01", channel="ВЭД", group="00001", name="Бриллианты", source="ФактПлан", mass="200.000"),
        _row(period="2027-01-01", channel="ВЭД", group="00001", name="Бриллианты", source="ФактБрак", mass="20.000"),
        _row(period="2027-01-01", channel="ВЭД", group="00007", name="Серебро цепи", source="ФактПлан", mass="30.000"),
    ]
    capture_id = await _publish(planning_client, auth_headers, rows)
    response = await planning_client.post(
        VERSIONS_URL,
        headers=auth_headers,
        json={
            "client_ref": "pv-hidden-1",
            "capture_id": capture_id,
            "basis_batch_id": None,
            "declared_batch_ids": [],
            "months": ["2026-12-01", "2027-01-01"],
            "locks": [False, True],
            "ost_assign": "2027-01-01",
            "comment": "031/П.4: скрытые группы и золото-правило",
        },
    )
    assert response.status_code == 200, response.text
    version_id = response.json()["version_id"]

    facts = await _version_rows(planning_sessionmaker, response.json()["load_batch_id"])
    orders = {(d, g, p): m for d, g, p, m in facts if d != "Итого"}
    output = {(g, p): m for d, g, p, m in facts if d == "Итого"}
    # Скрытые группы не операнды: в заказах/выпуске только 00001 и 00007.
    #    Январь (M1): влитие −ЗУ(12)=−50 в заказах; выпуск 180−50=130.
    assert orders == {
        ("ВЭД", "00001", "2026-12-01"): "50.00",
        ("ВЭД", "00001", "2027-01-01"): "-50.00",
    }
    assert output == {
        ("00001", "2027-01-01"): "130.00",  # 200 − 20 − 50 (запуск−брак+ЕщеЗаяв)
        ("00007", "2027-01-01"): "30.00",  # серебро — в плане выпуска есть
    }

    # Снимок сверки: ТОЛЬКО золото-группы — серебро/скрытые в balances не входят.
    async with planning_sessionmaker() as session:
        balances = (
            (
                await session.execute(
                    select(PlanBalanceSnapshot).where(
                        PlanBalanceSnapshot.version_id == version_id
                    )
                )
            )
            .scalars()
            .all()
        )
    assert {
        (snap.period.isoformat(), snap.analytic_group_code): (
            str(snap.delta_orders), str(snap.delta_output), str(snap.divergence)
        )
        for snap in balances
    } == {("2027-01-01", "00001"): ("-100.00", "130.00", "-230.00")}


async def _version_rows(
    sessionmaker: async_sessionmaker, load_batch_id: int
) -> tuple[tuple[str, str, str, str], ...]:
    """Строки записанной версии (план заказов + выпуск) — сортированный кортеж."""
    async with sessionmaker() as session:
        rows = (
            (
                await session.execute(
                    select(PlanOutputFact).where(PlanOutputFact.load_batch_id == load_batch_id)
                )
            )
            .scalars()
            .all()
        )
    return tuple(
        (row.direction_code, row.analytic_group_code, row.period.isoformat(), str(row.mass_g))
        for row in sorted(
            rows, key=lambda r: (r.direction_code, r.analytic_group_code, r.period)
        )
    )

async def test_no_basis_uses_annual_fallback(
    world, planning_client, auth_headers, planning_sessionmaker
) -> None:
    """basis_batch_id NULL → «План прошлый» от годовой версии (ГФП-фолбэк, В6)."""
    async with planning_sessionmaker() as session:
        session.add(
            LoadBatch(
                id=200,
                loaded_at=datetime(2026, 2, 1, 8, 0),
                loaded_by="op@karatov.co",
                source_file="annual.xlsx",
                param_year=2027,
                param_plan_kind="Годовой",
                as_of=date(2026, 2, 1),
                row_count=1,
                status="succeeded",
            )
        )
        session.add(
            PlanOutputFact(
                load_batch_id=200,
                period=date(2026, 12, 1),
                indicator_code="План выпуска",
                plan_kind_code="Годовой",
                direction_code="ВЭД",
                analytic_group_code="00001",
                contract_type_code="С покупателем",
                mass_g=Decimal("500.00"),
            )
        )
        await session.commit()

    response = await planning_client.post(
        VERSIONS_URL, headers=auth_headers,
        json=_body(world, client_ref="pv-annual", basis_batch_id=None),
    )
    assert response.status_code == 200, response.text
    load_batch_id = response.json()["load_batch_id"]
    async with planning_sessionmaker() as session:
        mass = (
            await session.scalar(
                select(PlanOutputFact.mass_g).where(
                    PlanOutputFact.load_batch_id == load_batch_id,
                    PlanOutputFact.direction_code == "ВЭД",
                    PlanOutputFact.period == date(2026, 12, 1),
                )
            )
        )
        # Закрытый декабрь: ez=0, pn = ЗУ + 0 = 100 (План прошлый годовой в формулу
        # входит, но закрытый месяц материализован — ЗУ решает).
        assert str(mass) == "100.00"




async def test_empty_basis_in_window_uses_annual_fallback(
    world, planning_client, auth_headers, planning_sessionmaker
) -> None:
    """030/П.8 (REQ-8, backlog 239): базис выбран, но строк в окне нет (живая
    приёмка 07.12: базис 2027-осей, окно 2026) → «План прошлый» из годового ФП —
    СЕРВЕР-эталон, фронт повторяет. Сценарий общий с фронтом
    (tests/golden/gfp_fallback_scenario.json; фронт-тест —
    web/src/plan/exportExcel.test.ts): базис 210 несёт 2027-03/04 (вне окна) и
    сентинел «Итого» в окне — сентинел не строка плана заказов, базис «пуст»."""
    scenario = json.loads(
        (Path(__file__).parent / "golden" / "gfp_fallback_scenario.json").read_text(
            encoding="utf-8"
        )
    )
    async with planning_sessionmaker() as session:
        session.add_all(
            [
                LoadBatch(
                    id=210,
                    loaded_at=datetime(2026, 11, 1, 8, 0),
                    loaded_by="op@karatov.co",
                    source_file="basis-2027.xlsx",
                    param_year=2027,
                    param_plan_kind="Оперативный",
                    as_of=date(2026, 11, 1),
                    row_count=len(scenario["basis_rows"]),
                    status="succeeded",
                    capture_id=world["capture_id"],
                ),
                LoadBatch(
                    id=211,
                    loaded_at=datetime(2026, 11, 15, 8, 0),
                    loaded_by="op@karatov.co",
                    source_file="annual-2027.xlsx",
                    param_year=2027,
                    param_plan_kind="Годовой",
                    as_of=date(2026, 11, 15),
                    row_count=len(scenario["annual_rows"]),
                    status="succeeded",
                    capture_id=world["capture_id"],
                ),
            ]
        )
        for batch_id, rows, kind in (
            (210, scenario["basis_rows"], "Оперативный"),
            (211, scenario["annual_rows"], "Годовой"),
        ):
            session.add_all(
                PlanOutputFact(
                    load_batch_id=batch_id,
                    period=date.fromisoformat(row["period"]),
                    indicator_code="План выпуска",
                    plan_kind_code=kind,
                    direction_code=row["direction_code"],
                    analytic_group_code=row["analytic_group_code"],
                    contract_type_code="С покупателем",
                    mass_g=Decimal(row["mass_g"]),
                )
                for row in rows
            )
        await session.commit()

    async def _rows_of(document: dict) -> tuple:
        response = await planning_client.post(
            VERSIONS_URL, headers=auth_headers, json=document
        )
        assert response.status_code == 200, response.text
        return await _version_rows(
            planning_sessionmaker, response.json()["load_batch_id"]
        )

    # A: базис 210 выбран, строки вне окна (2027-оси), сентинел в окне.
    # B: базиса нет вовсе. Свёртки обязаны совпасть — «План прошлый» в обоих
    # годовой (211), иначе базис-вне-окня менял бы итог (записанная ≠ предпросмотр).
    rows_empty = await _rows_of(
        _body(world, client_ref="pv-pp8-empty", basis_batch_id=210, months=scenario["window"])
    )
    rows_no_basis = await _rows_of(
        _body(world, client_ref="pv-pp8-none", basis_batch_id=None, months=scenario["window"])
    )
    assert rows_empty == rows_no_basis, "базис вне окна = отсутствие базиса (ГФП-фолбэк)"

    # Фикс числа (руками): февраль (ВЭД, 00001) — ПП годовой 999, а не базисные
    # 2027-оси: ПланНовый = 999 − ЗУ(0) + КМ(0) = 999; выпуск = 999 + 25 (перенос).
    orders = {(d, g, p): m for d, g, p, m in rows_empty if d != "Итого"}
    output = {(g, p): m for d, g, p, m in rows_empty if d == "Итого"}
    assert orders[("ВЭД", "00001", "2027-02-01")] == "999.00"
    assert output[("00001", "2027-02-01")] == "1024.00"

# --- П.2: согласование ------------------------------------------------------------


async def test_approve_draft_then_idempotent(
    world, planning_client, auth_headers, planning_sessionmaker
) -> None:
    created = await planning_client.post(
        VERSIONS_URL, headers=auth_headers, json=_body(world)
    )
    assert created.status_code == 200
    version_id = created.json()["version_id"]

    approved = await planning_client.post(
        f"{VERSIONS_URL}/{version_id}/approve", headers=auth_headers
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["approved"] is True
    assert approved.json()["status"] == "agreed"

    # Повтор — идемпотентен; строки версии не меняются.
    rows_before = await _counts(planning_sessionmaker)
    repeat = await planning_client.post(
        f"{VERSIONS_URL}/{version_id}/approve", headers=auth_headers
    )
    assert repeat.status_code == 200
    assert repeat.json()["approved"] is False
    assert await _counts(planning_sessionmaker) == rows_before

    async with planning_sessionmaker() as session:
        version = (
            (await session.execute(select(PlanVersion).where(PlanVersion.id == version_id)))
            .scalar_one()
        )
        assert version.status == "agreed"


async def test_approve_missing_version_404(world, planning_client, auth_headers) -> None:
    response = await planning_client.post(
        f"{VERSIONS_URL}/999999/approve", headers=auth_headers
    )
    assert response.status_code == 404


async def test_approve_purged_version_422(
    world, planning_client, auth_headers, planning_sessionmaker
) -> None:
    """Вычищенная версия (строки скрыты) согласованию не подлежит."""
    created = await planning_client.post(
        VERSIONS_URL, headers=auth_headers, json=_body(world)
    )
    version_id = created.json()["version_id"]
    load_batch_id = created.json()["load_batch_id"]
    async with planning_sessionmaker() as session:
        batch = (
            (await session.execute(select(LoadBatch).where(LoadBatch.id == load_batch_id)))
            .scalar_one()
        )
        batch.rows_purged_at = datetime(2026, 12, 1, 10, 0)
        await session.commit()

    response = await planning_client.post(
        f"{VERSIONS_URL}/{version_id}/approve", headers=auth_headers
    )
    assert response.status_code == 422
    assert "очисткой" in response.json()["detail"]


# --- П.3: identity цепочки ---------------------------------------------------------


async def test_correction_with_identity_new_version_same_plan(
    world, planning_client, auth_headers
) -> None:
    """Запись с identity → новая версия ТОГО ЖЕ плана (общая identity, оба в списке)."""
    first = await planning_client.post(
        VERSIONS_URL, headers=auth_headers, json=_body(world)
    )
    identity = first.json()["plan_identity"]
    first_batch = first.json()["load_batch_id"]

    # Корректировка: та же identity, базис — записанная версия.
    second = await planning_client.post(
        VERSIONS_URL, headers=auth_headers,
        json=_body(
            world,
            client_ref="pv-2",
            plan_identity=identity,
            basis_batch_id=first_batch,
        ),
    )
    assert second.status_code == 200, second.text
    assert second.json()["created"] is True
    assert second.json()["plan_identity"] == identity
    assert second.json()["status"] == "draft"

    vitrine = await planning_client.get(
        VITRINE_URL,
        headers=auth_headers,
        params={"start": "2026-12-01", "horizon": 3},
    )
    versions = vitrine.json()["basis"]["versions"]
    # 035/П.1: черновики в списке «Базис» НЕ показываются (только эталоны:
    # согласованные + файловые) — обе экран записи скрыты, список несёт 100.
    assert [item["load_batch_id"] for item in versions] == [100]

    # Согласование открывает эталон: pv-1 в списке с той же identity, дефолт
    # переезжает на него («Согласовать» → версия становится эталоном, П.1).
    approved = await planning_client.post(
        f"{VERSIONS_URL}/{first.json()['version_id']}/approve", headers=auth_headers
    )
    assert approved.status_code == 200, approved.text
    vitrine = await planning_client.get(
        VITRINE_URL,
        headers=auth_headers,
        params={"start": "2026-12-01", "horizon": 3},
    )
    versions = vitrine.json()["basis"]["versions"]
    assert [item["load_batch_id"] for item in versions] == [first_batch, 100]
    assert versions[0]["plan_identity"] == identity
    assert versions[0]["plan_status"] == "agreed"

    # Без identity — новый план (своя цепочка). Базис — ПОСЛЕДНЯЯ версия: pv-2
    # сделал pv-1 несвежим (та же ось 2026/Оперативный, свежее loaded_at) — запись
    # от старого базиса честно 409, тест берёт живой операнд.
    third = await planning_client.post(
        VERSIONS_URL, headers=auth_headers,
        json=_body(
            world,
            client_ref="pv-3",
            basis_batch_id=second.json()["load_batch_id"],
            declared_batch_ids=[],
        ),
    )
    assert third.status_code == 200, third.text
    assert third.json()["plan_identity"] != identity

async def test_stale_409_capture_axis_only(
    world, planning_client, auth_headers, planning_sessionmaker
) -> None:
    """036/П.1 (актуализация 035/П.5): 409 записи — ОДНА ось, слепок.

Прежде (035) 409 нёс fresh_operands ОБЕИХ осей — выбранная не-последняя
версия объявлялась «устаревшей основой», экран подменял её головой оси
(живой дефект №27 16.12). Решение В1: ось «основа-версия» убрана — свежая
версия 101 той же оси НЕ операнд ответа (load_batch=None), 409 только по
слепку. Повтор с применённым слепком при НЕизменном родителе 100 — 200 без
второго 409: выбранная версия не подменяется, цикл один."""
    fresh_capture = await _publish(
        planning_client,
        auth_headers,
        [_row(period="2027-01-01", channel="ВЭД", group="00001", name="Бриллианты",
              source="ЗаяУтв", mass="1.000")],
        as_of=datetime(2027, 1, 16, 9, 0, 0),
    )
    async with planning_sessionmaker() as session:
        session.add(
            LoadBatch(
                id=101,
                loaded_at=datetime(2026, 11, 25, 8, 0),
                loaded_by="op@karatov.co",
                source_file="fresh.xlsx",
                param_year=2027,
                param_plan_kind="Оперативный",
                as_of=date(2026, 11, 25),
                row_count=1,
                status="succeeded",
                capture_id=world["capture_id"],
            )
        )
        await session.commit()

    first = await planning_client.post(
        VERSIONS_URL, headers=auth_headers, json=_body(world, client_ref="pv-both-1")
    )
    assert first.status_code == 409, first.text
    fresh = first.json()["detail"]["fresh_operands"]
    # ОДНА ось: свежий слепок; свежая версия 101 оси — НЕ операнд ответа.
    assert fresh["capture"]["capture_id"] == fresh_capture
    assert fresh["load_batch"] is None

    # Повтор с применённым СЛЕПОКОМ, родитель прежний (не-последний) — без 409.
    second = await planning_client.post(
        VERSIONS_URL,
        headers=auth_headers,
        json=_body(
            world,
            client_ref="pv-both-2",
            capture_id=fresh_capture,
            parent_batch_id=100,
        ),
    )
    assert second.status_code == 200, second.text
    assert second.json()["created"] is True
    async with planning_sessionmaker() as session:
        parent = await session.scalar(
            select(PlanVersion.parent_batch_id).where(
                PlanVersion.id == second.json()["version_id"]
            )
        )
        assert parent == 100  # выбранная версия не подменена головой оси


async def test_correction_accumulates_chain_inputs(
    world, planning_client, auth_headers, planning_sessionmaker
) -> None:
    """035/П.4 (снимает живой дефект 6): запись в корректировке — новая версия
    цепочки НЕСЁТ ВСЕ накопленные корректировки (входы последней версии +
    текущие черновики): POST с набором = пачки v1 + новая пачка; витрина с
    version_batch_id новой записи воспроизводит обе, свежая правка
    перекрывает по max(batch_id) ВНУТРИ набора. Ранее каждая версия несла
    только свою пачку — накопления не было («в запись попала только
    последняя корректировка»)."""
    first = await planning_client.post(
        VERSIONS_URL, headers=auth_headers, json=_body(world, client_ref="pv-acc-1")
    )
    assert first.status_code == 200, first.text
    v1 = first.json()

    # Корректировка поверх v1: та же identity, новый родитель; набор входов =
    # пачки v1 (corr/trf) + НОВАЯ пачка (свежая правка того же ключа).
    second_batch = await _declare(
        planning_client,
        auth_headers,
        "pv-acc-2",
        [_declared_row(world["capture_id"], mass_g="20.000")],
    )
    second = await planning_client.post(
        VERSIONS_URL,
        headers=auth_headers,
        json=_body(
            world,
            client_ref="pv-acc-2",
            plan_identity=v1["plan_identity"],
            parent_batch_id=v1["load_batch_id"],
            declared_batch_ids=[world["corr_batch"], world["trf_batch"], second_batch],
        ),
    )
    assert second.status_code == 200, second.text
    v2 = second.json()
    assert v2["created"] is True
    assert v2["plan_identity"] == v1["plan_identity"]

    # Воспроизведение цепочки: scoped от v2 — весь набор, действующее значение
    # ключа — свежая правка (20.000), перенос набора v1 — жив.
    vitrine = await planning_client.get(
        VITRINE_URL,
        headers=auth_headers,
        params={
            "start": "2026-12-01",
            "horizon": 3,
            "version_batch_id": v2["load_batch_id"],
        },
    )
    assert vitrine.status_code == 200, vitrine.text
    body = vitrine.json()
    corrections = {
        (row["direction_code"], row["period"]): row["mass_g"]
        for row in body["declared_current"]
    }
    assert corrections[("ВЭД", "2027-01-01")] == "20.000"
    assert len(body["transfers"]) == 1  # перенос набора v1 воспроизводится

    # 036/П.1 (REQ-2, живой кейс №27 16.12): запись от НЕ-последней версии
    # цепочки — v3 свежее v2 существует, но выбор v2 — решение пользователя:
    # запись проходит БЕЗ 409, родитель/identity от v2, входы = входы v2 +
    # новая пачка (НЕ входы v3 — «свежего поверх выбора» не существует).
    third_batch = await _declare(
        planning_client,
        auth_headers,
        "pv-acc-3",
        [_declared_row(world["capture_id"], mass_g="30.000")],
    )
    third = await planning_client.post(
        VERSIONS_URL,
        headers=auth_headers,
        json=_body(
            world,
            client_ref="pv-acc-3",
            plan_identity=v1["plan_identity"],
            parent_batch_id=v2["load_batch_id"],
            declared_batch_ids=[
                world["corr_batch"], world["trf_batch"], second_batch, third_batch
            ],
        ),
    )
    assert third.status_code == 200, third.text
    v3 = third.json()
    assert v3["plan_identity"] == v1["plan_identity"]

    fourth_batch = await _declare(
        planning_client,
        auth_headers,
        "pv-acc-4",
        [_declared_row(world["capture_id"], mass_g="40.000")],
    )
    from_notlatest = await planning_client.post(
        VERSIONS_URL,
        headers=auth_headers,
        json=_body(
            world,
            client_ref="pv-acc-4",
            plan_identity=v2["plan_identity"],
            parent_batch_id=v2["load_batch_id"],  # v2 — НЕ последняя (есть v3)
            declared_batch_ids=[
                world["corr_batch"], world["trf_batch"], second_batch, fourth_batch
            ],
        ),
    )
    assert from_notlatest.status_code == 200, from_notlatest.text
    v4 = from_notlatest.json()
    assert v4["plan_identity"] == v1["plan_identity"]  # identity = выбранной v2
    async with planning_sessionmaker() as session:
        parent = await session.scalar(
            select(PlanVersion.parent_batch_id).where(
                PlanVersion.id == v4["version_id"]
            )
        )
        assert parent == v2["load_batch_id"]  # родитель = выбранная версия
        inputs = set(
            (
                await session.execute(
                    select(PlanVersionInput.declared_batch_id).where(
                        PlanVersionInput.version_id == v4["version_id"]
                    )
                )
            ).scalars()
        )
        # входы = строки входов v2 (corr/trf/second) + новая пачка; v3 НЕТ.
        assert inputs == {
            world["corr_batch"], world["trf_batch"], second_batch, fourth_batch
        }

    # Витрина от записи от v2: действующее значение ключа — свежая правка
    # (40.000), перенос набора жив; входы v3 в запись не попали.
    vitrine4 = await planning_client.get(
        VITRINE_URL,
        headers=auth_headers,
        params={
            "start": "2026-12-01",
            "horizon": 3,
            "version_batch_id": v4["load_batch_id"],
        },
    )
    assert vitrine4.status_code == 200, vitrine4.text
    body4 = vitrine4.json()
    corrections4 = {
        (row["direction_code"], row["period"]): row["mass_g"]
        for row in body4["declared_current"]
    }
    assert corrections4[("ВЭД", "2027-01-01")] == "40.000"
    assert len(body4["transfers"]) == 1



# --- П.5: витрина после записи (списки селектов) -----------------------------------


async def test_vitrine_lists_version_fields_and_capture_plan_count(
    world, planning_client, auth_headers
) -> None:
    """basis.versions несёт план-поля; captures — счётчик планов слепка."""
    before = await planning_client.get(
        VITRINE_URL, headers=auth_headers,
        params={"start": "2026-12-01", "horizon": 3},
    )
    capture_entry = next(
        item for item in before.json()["captures"]
        if item["capture_id"] == world["capture_id"]
    )
    assert capture_entry["plan_count"] == 1  # базис 100 привязан к слепку

    created = await planning_client.post(
        VERSIONS_URL, headers=auth_headers, json=_body(world)
    )
    assert created.status_code == 200

    after = await planning_client.get(
        VITRINE_URL,
        headers=auth_headers,
        params={"start": "2026-12-01", "horizon": 3},
    )
    body = after.json()
    # 035/П.1: черновик в списке «Базис» НЕ показывается — созданная запись
    # скрыта (эталоны — согласованные + файловые).
    assert all(
        item["load_batch_id"] != created.json()["load_batch_id"]
        for item in body["basis"]["versions"]
    )
    # «Согласовать» → версия становится эталоном: поля записи в списке.
    approved = await planning_client.post(
        f"{VERSIONS_URL}/{created.json()['version_id']}/approve",
        headers=auth_headers,
    )
    assert approved.status_code == 200, approved.text
    after = await planning_client.get(
        VITRINE_URL,
        headers=auth_headers,
        params={"start": "2026-12-01", "horizon": 3},
    )
    body = after.json()
    top = body["basis"]["versions"][0]
    assert top["load_batch_id"] == created.json()["load_batch_id"]
    assert top["plan_version_id"] == created.json()["version_id"]
    assert top["plan_status"] == "agreed"
    assert top["plan_identity"] == created.json()["plan_identity"]
    assert top["plan_comment"] == "первая версия экрана"
    assert len(body["basis"]["versions"]) <= 6  # топ-5 + дописанный дефолт

    capture_entry = next(
        item for item in body["captures"]
        if item["capture_id"] == world["capture_id"]
    )
    assert capture_entry["plan_count"] == 2  # базис 100 + экранная версия

    # Файловые версии списка — с NULL-полями заголовка.
    file_based = next(
        item for item in body["basis"]["versions"]
        if item["load_batch_id"] == 100
    )
    assert file_based["plan_version_id"] is None
    assert file_based["plan_status"] is None


# --- П.5: capture_id-параметр витрины (селект слепка) --------------------------------


async def test_vitrine_capture_id_param_selects_snapshot(
    world, planning_client, auth_headers
) -> None:
    """Явный capture_id собирает срез от указанного слепка; дефолт — последний."""
    older = await _publish(
        planning_client, auth_headers,
        [_row(period="2027-01-01", channel="ВЭД", group="00001", name="Бриллианты",
              source="ЗаяУтв", mass="777.000")],
        as_of=datetime(2026, 11, 10, 9, 0, 0),
    )
    # Дефолт — последний принятый summary (слепок-основа мира, он свежее older).
    latest = await planning_client.get(
        VITRINE_URL, headers=auth_headers,
        params={"start": "2026-12-01", "horizon": 3},
    )
    assert latest.json()["snapshot"]["capture_id"] == world["capture_id"]

    # Явный выбор старого слепка: факты его строк, snapshot — его capture_id.
    chosen = await planning_client.get(
        VITRINE_URL, headers=auth_headers,
        params={"start": "2026-12-01", "horizon": 2, "capture_id": older},
    )
    assert chosen.status_code == 200, chosen.text
    body = chosen.json()
    assert body["snapshot"]["capture_id"] == older
    masses = {f["mass_g"] for f in body["facts"]}
    assert masses == {"777.000"}


async def test_vitrine_capture_id_422_on_unknown_and_non_summary(
    world, planning_client, auth_headers
) -> None:
    """Несуществующий слепок и не-summary зерно — 422 (селект среза ФД §2)."""
    unknown = await planning_client.get(
        VITRINE_URL, headers=auth_headers, params={"capture_id": 999999}
    )
    assert unknown.status_code == 422
    assert "не найден" in unknown.json()["detail"]

    # Детальный слепок — заводская строка фикстуры (detail-зерно несёт request_ref
    # и прочие ссылки заявки; самодельная строка summary-формата его не собирает).
    detail_rows = [make_row(1, GRAIN_DETAIL)]
    meta = make_meta(detail_rows, GRAIN_DETAIL, as_of=NEW_AS_OF, fingerprint="d" * 64)
    rows_gz = gzip_bytes(rows_to_csv(detail_rows, GRAIN_DETAIL))
    response = await planning_client.post(
        CAPTURE_LOAD_URL, headers=auth_headers, files=upload_files(
            __import__("json").dumps(meta, ensure_ascii=False), rows_gz
        )
    )
    assert response.status_code == 201, response.text
    detail_capture_id = response.json()["capture_id"]

    not_summary = await planning_client.get(
        VITRINE_URL, headers=auth_headers, params={"capture_id": detail_capture_id}
    )
    assert not_summary.status_code == 422
    assert "только зерно" in not_summary.json()["detail"]


async def test_vitrine_captures_list_limited_to_five(
    world, planning_client, auth_headers
) -> None:
    """Селект слепка — последние 5: шестой и старее в список не входят."""
    for day in range(1, 6):
        await _publish(
            planning_client, auth_headers,
            [_row(period="2027-01-01", channel="ВЭД", group="00001", name="Бриллианты",
                  source="ЗаяУтв", mass=f"{day}.000")],
            as_of=datetime(2026, 11, day, 9, 0, 0),
        )
    body = await planning_client.get(
        VITRINE_URL, headers=auth_headers, params={"start": "2026-12-01", "horizon": 3}
    )
    captures = body.json()["captures"]
    assert len(captures) == 5
    # Порядок — свежие первыми: слепок мира (15.01.27) свежее публикаций 1–5.11.26.
    assert captures[0]["as_of"].startswith("2027-01-15")
    assert captures[0]["capture_id"] == world["capture_id"]
    # Шестой по свежести (публикация 1.11) в список не входит.
    assert all(not item["as_of"].startswith("2026-11-01") for item in captures)


# --- читательская сторона: повтор записи не зависит от свежести ---------------------


async def test_declared_rows_are_not_duplicated(
    world, planning_client, auth_headers, planning_sessionmaker
) -> None:
    """Строки declared-регистра не меняются записью версии (read-only операнды)."""
    async with planning_sessionmaker() as session:
        before = int(
            await session.scalar(select(func.count()).select_from(DeclaredInputRow)) or 0
        )
    await planning_client.post(VERSIONS_URL, headers=auth_headers, json=_body(world))
    await planning_client.post(VERSIONS_URL, headers=auth_headers, json=_body(world))
    async with planning_sessionmaker() as session:
        after = int(
            await session.scalar(select(func.count()).select_from(DeclaredInputRow)) or 0
        )
    assert before == after == 2

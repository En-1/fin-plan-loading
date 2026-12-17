"""Write-путь регистра объявленных входов (фича 019, US1–US4).

US1 — корректировка: приём, идемпотентность `client_ref`, конфликт ключа, вторая
правка, негативные 422; после любого отказа — «в регистре ноль новых записей»
(канон SC-002 спеки 017). US2 — перенос: вторая ось различает строки. US3 —
`409 stale_basis` со свежими операндами. US4 — откат новой правкой.

Операнды сеются напрямую (слепки/версии плана) — регистр ссылается на них read-only.
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from db.models import (
    CaptureBatch,
    DeclaredInputAudit,
    DeclaredInputBatch,
    DeclaredInputRow,
    LoadBatch,
)

LOAD_URL = "/api/v1/fin-plan/declared-inputs/load"

PERIOD = "2026-12-01"
REQUEST_PERIOD = "2026-12-01"
DIRECTION = "Розница"
GROUP = "00001"


async def _seed_operands(sessionmaker: async_sessionmaker[AsyncSession]) -> dict:
    """Операнды: слепок 43 (жилой) и версия плана 12 (оси 2027/Оперативный).

    Свежие/чужие варианты (44 — свежий слепок того же зерна; 13 — свежая версия той же
    оси; 14 — свежая версия ДРУГОЙ оси; 45 — слепок другого зерна; 46 — скрытый слепок)
    — каждый тест добавляет сам, чтобы базовая правка оставалась актуальной.
    """
    async with sessionmaker() as session:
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
    return {"capture_id": 43, "load_batch_id": 12}


async def _add_capture(
    sessionmaker: async_sessionmaker[AsyncSession],
    capture_id: int,
    *,
    grain: str = "detail",
    as_of: datetime,
    rows_purged_at: datetime | None = None,
) -> None:
    async with sessionmaker() as session:
        session.add(
            CaptureBatch(
                capture_id=capture_id,
                as_of=as_of,
                grain=grain,
                fingerprint=f"{capture_id:064x}",
                row_count=1,
                checksum_qty_pcs=Decimal("1.000"),
                checksum_mass_g=Decimal("1.000"),
                status="accepted",
                loaded_by="finplan-job@karatov.co",
                rows_purged_at=rows_purged_at,
            )
        )
        await session.commit()


async def _add_load_batch(
    sessionmaker: async_sessionmaker[AsyncSession],
    batch_id: int,
    *,
    plan_kind: str,
    loaded_at: datetime,
) -> None:
    async with sessionmaker() as session:
        session.add(
            LoadBatch(
                id=batch_id,
                loaded_at=loaded_at,
                loaded_by="op@karatov.co",
                source_file=f"plan-{batch_id}.xlsx",
                param_year=2027,
                param_plan_kind=plan_kind,
                as_of=loaded_at.date(),
                row_count=10,
                status="succeeded",
            )
        )
        await session.commit()


def _row(**overrides) -> dict:
    values = {
        "period": PERIOD,
        "request_period": REQUEST_PERIOD,
        "direction_code": DIRECTION,
        "analytic_group_code": GROUP,
        "mass_g": "1500.000",
        "origin": "manual",
        "capture_id": 43,
        "load_batch_id": 12,
        "external_ref": "письмо №58",
    }
    values.update(overrides)
    return values


def _body(client_ref: str, rows: list[dict], **extra) -> dict:
    document = {"client_ref": client_ref, "rows": rows}
    document.update(extra)
    return document


async def _register_counts(sessionmaker: async_sessionmaker[AsyncSession]) -> tuple[int, int, int]:
    """Сколько записей в регистре: версии/строки/аудит — «нетронут» = (0, 0, 0)."""
    async with sessionmaker() as session:
        batches = await session.scalar(select(func.count()).select_from(DeclaredInputBatch))
        rows = await session.scalar(select(func.count()).select_from(DeclaredInputRow))
        audit = await session.scalar(select(func.count()).select_from(DeclaredInputAudit))
    return batches or 0, rows or 0, audit or 0


@pytest.fixture
async def seeded(planning_sessionmaker):
    await _seed_operands(planning_sessionmaker)
    return planning_sessionmaker


# --- US1: корректировка ----------------------------------------------------------------------


async def test_correction_is_accepted_writes_version_rows_audit(
    planning_client, auth_headers, seeded
) -> None:
    response = await planning_client.post(
        LOAD_URL, headers=auth_headers, json=_body("qs-001", [_row()])
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["created"] is True
    assert body["row_count"] == 1

    sessionmaker = seeded
    async with sessionmaker() as session:
        batch = (await session.execute(select(DeclaredInputBatch))).scalar_one()
        assert batch.client_ref == "qs-001"
        assert batch.row_count == 1
        row = (await session.execute(select(DeclaredInputRow))).scalar_one()
        assert row.mass_g == Decimal("1500.000")
        assert row.origin == "manual"
        assert row.capture_id == 43 and row.load_batch_id == 12
        assert row.request_period == row.period
        audit = (await session.execute(select(DeclaredInputAudit))).scalar_one()
        assert audit.old_mass_g is None  # первая правка: NULL ≠ 0
        assert audit.new_mass_g == Decimal("1500.000")
        assert audit.external_ref == "письмо №58"
        assert audit.loaded_by == "user@karatov.co"


async def test_repeat_by_same_client_ref_is_idempotent(
    planning_client, auth_headers, seeded
) -> None:
    first = await planning_client.post(
        LOAD_URL, headers=auth_headers, json=_body("qs-001", [_row()])
    )
    assert first.status_code == 200 and first.json()["created"] is True

    second = await planning_client.post(
        LOAD_URL, headers=auth_headers, json=_body("qs-001", [_row()])
    )
    assert second.status_code == 200, second.text
    assert second.json()["created"] is False
    assert second.json()["batch_id"] == first.json()["batch_id"]

    assert await _register_counts(seeded) == (1, 1, 1)


async def test_same_client_ref_with_other_body_is_conflict(
    planning_client, auth_headers, seeded
) -> None:
    await planning_client.post(
        LOAD_URL, headers=auth_headers, json=_body("qs-001", [_row()])
    )
    changed = _body("qs-001", [_row(mass_g="999.000")])
    response = await planning_client.post(LOAD_URL, headers=auth_headers, json=changed)
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "client_ref_conflict"
    assert await _register_counts(seeded) == (1, 1, 1)


async def test_second_edit_records_previous_value(
    planning_client, auth_headers, seeded
) -> None:
    await planning_client.post(
        LOAD_URL, headers=auth_headers, json=_body("qs-001", [_row()])
    )
    second = await planning_client.post(
        LOAD_URL, headers=auth_headers, json=_body("qs-002", [_row(mass_g="700.000")])
    )
    assert second.status_code == 200

    sessionmaker = seeded
    async with sessionmaker() as session:
        audits = (
            (await session.execute(select(DeclaredInputAudit).order_by(DeclaredInputAudit.id)))
            .scalars()
            .all()
        )
        assert [a.old_mass_g for a in audits] == [None, Decimal("1500.000")]
        assert [a.new_mass_g for a in audits] == [
            Decimal("1500.000"),
            Decimal("700.000"),
        ]


# --- US1: негативные 422 (каждый — регистр нетронут) ------------------------------------------


async def _assert_rejected(
    planning_client, auth_headers, seeded, document: dict, *, fragment: str
) -> None:
    response = await planning_client.post(LOAD_URL, headers=auth_headers, json=document)
    assert response.status_code == 422, response.text
    assert fragment in response.json()["detail"]
    assert await _register_counts(seeded) == (0, 0, 0)


async def test_empty_rows_rejected(planning_client, auth_headers, seeded) -> None:
    await _assert_rejected(planning_client, auth_headers, seeded, _body("qs-x", []), fragment="пустая пачка")


async def test_duplicate_full_key_in_batch_rejected(planning_client, auth_headers, seeded) -> None:
    await _assert_rejected(
        planning_client,
        auth_headers,
        seeded,
        _body("qs-x", [_row(), _row()]),
        fragment="дубль полного ключа",
    )


async def test_unknown_direction_rejected(planning_client, auth_headers, seeded) -> None:
    await _assert_rejected(
        planning_client,
        auth_headers,
        seeded,
        _body("qs-x", [_row(direction_code="Нет такого")]),
        fragment="dict_plan_direction",
    )


async def test_unknown_group_rejected(planning_client, auth_headers, seeded) -> None:
    await _assert_rejected(
        planning_client,
        auth_headers,
        seeded,
        _body("qs-x", [_row(analytic_group_code="99999")]),
        fragment="аналитических групп",
    )


async def test_missing_capture_rejected(planning_client, auth_headers, seeded) -> None:
    await _assert_rejected(
        planning_client, auth_headers, seeded, _body("qs-x", [_row(capture_id=999)]), fragment="слепка не существует"
    )


async def test_missing_load_batch_rejected(planning_client, auth_headers, seeded) -> None:
    await _assert_rejected(
        planning_client,
        auth_headers,
        seeded,
        _body("qs-x", [_row(load_batch_id=999)]),
        fragment="версии плана не существует",
    )


async def test_hidden_capture_rejected(planning_client, auth_headers, seeded) -> None:
    await _add_capture(
        seeded,
        46,
        as_of=datetime(2026, 11, 17, 5, 0, 0),
        rows_purged_at=datetime(2026, 11, 17, 9, 0, 0),
    )
    await _assert_rejected(
        planning_client, auth_headers, seeded, _body("qs-x", [_row(capture_id=46)]), fragment="скрыты очисткой"
    )


async def test_negative_transfer_accepted(
    planning_client, auth_headers, seeded
) -> None:
    """033/П.6: минус у ПЕРЕНОСА (оси различны) — знаковая величина, принимается:
    −M тождественен обратному переносу X+1 → X (transfer_cell: to +M, from −M)."""
    response = await planning_client.post(
        LOAD_URL,
        headers=auth_headers,
        json=_body(
            "qs-negtrf",
            [_row(request_period="2026-11-01", mass_g="-100.000")],
        ),
    )
    assert response.status_code == 200, response.text

    current = await planning_client.get(
        "/api/v1/fin-plan/declared-inputs/current", headers=auth_headers
    )
    items = current.json()["items"]
    assert len(items) == 1
    assert items[0]["mass_g"] == "-100.000"

    audit = await planning_client.get(
        "/api/v1/fin-plan/declared-inputs/audit", headers=auth_headers
    )
    entries = audit.json()["items"]
    assert entries[0]["new_mass_g"] == "-100.000"


async def test_zero_transfer_rejected(planning_client, auth_headers, seeded) -> None:
    """033/П.6: нулевой перенос — пустой итог (отмена живёт у корректировки): 422."""
    await _assert_rejected(
        planning_client,
        auth_headers,
        seeded,
        _body(
            "qs-x",
            [_row(request_period="2026-11-01", mass_g="0.000")],
        ),
        fragment="0 запрещён",
    )


async def test_negative_correction_accepted(
    planning_client, auth_headers, seeded
) -> None:
    """030/П.2: минус у КОРРЕКТИРОВКИ (оси равны) — аддитивная дельта ЕщеЗаяв,
    принимается («клиент заказал меньше», живая приёмка 07.12)."""
    response = await planning_client.post(
        LOAD_URL, headers=auth_headers, json=_body("qs-neg1", [_row(mass_g="-500.000")])
    )
    assert response.status_code == 200, response.text

    current = await planning_client.get(
        "/api/v1/fin-plan/declared-inputs/current", headers=auth_headers
    )
    items = current.json()["items"]
    assert len(items) == 1
    assert items[0]["mass_g"] == "-500.000"

    audit = await planning_client.get(
        "/api/v1/fin-plan/declared-inputs/audit", headers=auth_headers
    )
    entries = audit.json()["items"]
    assert len(entries) == 1
    assert entries[0]["old_mass_g"] is None
    assert entries[0]["new_mass_g"] == "-500.000"


async def test_overprecise_mass_rejected(planning_client, auth_headers, seeded) -> None:
    await _assert_rejected(
        planning_client, auth_headers, seeded, _body("qs-x", [_row(mass_g="1.50005")]), fragment="знаков"
    )


async def test_mass_above_15_integer_digits_rejected(
    planning_client, auth_headers, seeded
) -> None:
    """SF-1 (бэклог 019, класс S1): >15 целых разрядов переполняет NUMERIC(18,3) на
    INSERT — DataError и 500 вместо отказа валидации. Граница обязана отбиваться 422,
    как нижняя и масштаб."""
    await _assert_rejected(
        planning_client,
        auth_headers,
        seeded,
        _body("qs-x", [_row(mass_g="10000000000000000.000")]),  # 16 целых разрядов
        fragment="целых разрядов",
    )


async def test_mass_at_15_integer_digits_is_legal(
    planning_client, auth_headers, seeded
) -> None:
    """Граница ровно на 15 целых разрядах — легальна: правило отрезает переполнение
    колонки, а не заводит свой предметный потолок массы."""
    response = await planning_client.post(
        LOAD_URL, headers=auth_headers, json=_body("qs-15", [_row(mass_g="999999999999999.000")])
    )
    assert response.status_code == 200, response.text


async def test_mid_month_period_rejected(planning_client, auth_headers, seeded) -> None:
    await _assert_rejected(
        planning_client, auth_headers, seeded, _body("qs-x", [_row(period="2026-12-15")]), fragment="первый день месяца"
    )


async def test_unknown_origin_rejected(planning_client, auth_headers, seeded) -> None:
    await _assert_rejected(
        planning_client, auth_headers, seeded, _body("qs-x", [_row(origin="divine")]), fragment="origin"
    )


async def test_unknown_reverts_batch_rejected(planning_client, auth_headers, seeded) -> None:
    await _assert_rejected(
        planning_client,
        auth_headers,
        seeded,
        _body("qs-x", [_row()], reverts_batch_id=777),
        fragment="откатывать нечего",
    )


async def test_zero_mass_is_legal(planning_client, auth_headers, seeded) -> None:
    """0 — согласованный «пустой остаток», не пустая ячейка (Р-5, NULL ≠ 0)."""
    response = await planning_client.post(
        LOAD_URL, headers=auth_headers, json=_body("qs-0", [_row(mass_g="0.000")])
    )
    assert response.status_code == 200, response.text


async def test_empty_external_ref_is_legal(planning_client, auth_headers, seeded) -> None:
    """031/П.3 (REQ-3): `external_ref` опционален — пустая строка (после trim)
    ВАЛИДНА: фронт с 030 шлёт "" при незаданном основании, сервер отвечал 422
    «пусто». Длинная строка (400) — как раньше; 401-я — отказ."""
    response = await planning_client.post(
        LOAD_URL, headers=auth_headers, json=_body("qs-er1", [_row(external_ref="")])
    )
    assert response.status_code == 200, response.text
    assert response.json()["row_count"] == 1

    async with seeded() as session:
        audit = (await session.execute(select(DeclaredInputAudit))).scalar_one()
        # Хранение — пустой строкой: колонка NOT NULL, NULL-семантики нет.
        assert audit.external_ref == ""

    at_limit = await planning_client.post(
        LOAD_URL,
        headers=auth_headers,
        json=_body("qs-er2", [_row(external_ref="Р" * 400)]),
    )
    assert at_limit.status_code == 200, at_limit.text
    over_limit = await planning_client.post(
        LOAD_URL,
        headers=auth_headers,
        json=_body("qs-er3", [_row(external_ref="Р" * 401)]),
    )
    assert over_limit.status_code == 422
    # Отказ длины — на СЛОЕ ФОРМЫ (pydantic max_length): структура FastAPI
    # detail: [...], не доменное сообщение (контракт-дока §1).


# --- US2: перенос (вторая ось) ---------------------------------------------------------------


async def test_transfer_coexists_with_correction_on_same_tuple(
    planning_client, auth_headers, seeded
) -> None:
    response = await planning_client.post(
        LOAD_URL,
        headers=auth_headers,
        json=_body(
            "qs-t1",
            [
                _row(),  # корректировка: оси равны
                _row(request_period="2026-11-01", mass_g="300.000"),  # перенос: оси различны
            ],
        ),
    )
    assert response.status_code == 200, response.text
    assert response.json()["row_count"] == 2

    current = await planning_client.get(
        "/api/v1/fin-plan/declared-inputs/current",
        headers=auth_headers,
        params={"period": PERIOD},
    )
    items = current.json()["items"]
    assert len(items) == 2
    by_request_period = {item["request_period"]: item for item in items}
    assert by_request_period[PERIOD]["mass_g"] == "1500.000"
    assert by_request_period["2026-11-01"]["mass_g"] == "300.000"


# --- US3: stale basis -------------------------------------------------------------------------


async def test_stale_capture_rejected_with_fresh_operand(
    planning_client, auth_headers, seeded
) -> None:
    await _add_capture(seeded, 44, as_of=datetime(2026, 11, 17, 7, 0, 0))
    response = await planning_client.post(
        LOAD_URL, headers=auth_headers, json=_body("qs-s1", [_row(capture_id=43)])
    )
    assert response.status_code == 409, response.text
    body = response.json()["detail"]
    assert body["code"] == "stale_basis"
    assert body["fresh_operands"]["capture"]["capture_id"] == 44
    assert await _register_counts(seeded) == (0, 0, 0)


async def test_write_from_nonlatest_load_batch_passes(
    planning_client, auth_headers, seeded
) -> None:
    """036/П.1 (REQ-1): свежесть записи — только ось слепка.

Строки пачки несут РОДИТЕЛЯ записи версии («поверх чего пишем» — выбор
пользователя): свежая версия 13 той же оси НЕ объявляет основу 12
«устаревшей» (до 036 — 409 fresh_operands.load_batch; живой кейс №27 —
подмена выбранной версии головой оси)."""
    await _add_load_batch(
        seeded, 13, plan_kind="Оперативный", loaded_at=datetime(2026, 11, 12, 8, 0, 0)
    )
    response = await planning_client.post(
        LOAD_URL, headers=auth_headers, json=_body("qs-s2", [_row(load_batch_id=12)])
    )
    assert response.status_code == 200, response.text
    assert response.json()["row_count"] == 1


async def test_fresher_plan_of_other_axis_is_not_stale(
    planning_client, auth_headers, seeded
) -> None:
    """Годовой план свежее оперативного не меняет базис оперативного расчёта."""
    await _add_load_batch(
        seeded, 14, plan_kind="Годовой", loaded_at=datetime(2026, 11, 16, 8, 0, 0)
    )
    response = await planning_client.post(
        LOAD_URL, headers=auth_headers, json=_body("qs-s3", [_row(load_batch_id=12)])
    )
    assert response.status_code == 200, response.text


async def test_fresher_capture_of_other_grain_is_not_stale(
    planning_client, auth_headers, seeded
) -> None:
    """Свежий слепок ДРУГОГО зерна не конкурирует с операндом правки (clarify K5)."""
    await _add_capture(seeded, 45, grain="summary", as_of=datetime(2026, 11, 17, 8, 0, 0))
    response = await planning_client.post(
        LOAD_URL, headers=auth_headers, json=_body("qs-s4", [_row(capture_id=43)])
    )
    assert response.status_code == 200, response.text


async def test_only_batch_in_axis_writes_without_stale_self(
    planning_client, auth_headers, seeded
) -> None:
    """П.1 (030): ось с единственным succeeded-батчем — запись входов этим батчем
    не блокируется самим собой. Живой кейс приёмки 027: батч 19, POST получал
    «базис 19 устарел: есть свежая версия 19» — «Сохранить» закрыто навсегда."""
    response = await planning_client.post(
        LOAD_URL, headers=auth_headers, json=_body("qs-p1a", [_row()])
    )
    assert response.status_code == 200, response.text


async def test_freshness_query_excludes_basis_itself(seeded) -> None:
    """П.1 (030), корень живого кейса: хранимый loaded_at из-за округления точности
    СУБД (datetime MS SQL — шаг 3,33 мс) может быть строго больше связываемого
    параметра. Без `id != basis.id` запрос свежести возвращал САМ базис → вечный 409
    (батч 19 оси 2027/Оперативный, as_of 2027-12-01)."""
    from app.declared_inputs.writer import check_fresh_load_batch

    stored = datetime(2026, 12, 7, 12, 0, 0, 333333)  # как легла строка в СУБД
    async with seeded() as session:
        session.add(
            LoadBatch(
                id=19,
                loaded_at=stored,
                loaded_by="op@karatov.co",
                source_file="plan-19.xlsx",
                param_year=2027,
                param_plan_kind="Оперативный",
                as_of=stored.date(),
                row_count=10,
                status="succeeded",
            )
        )
        await session.commit()

        # Базис в памяти: параметр связывания меньше хранимого значения той же строки —
        # ровно расклад живого контура. Сам базис не «свежее сам себя»: не поднимает stale.
        basis = LoadBatch(
            id=19,
            param_year=2027,
            param_plan_kind="Оперативный",
            loaded_at=datetime(2026, 12, 7, 12, 0, 0),
            status="succeeded",
        )
        await check_fresh_load_batch(session, basis)


async def test_two_operators_same_key_both_live(
    planning_client, auth_headers, seeded
) -> None:
    """Конкуренция без блокировок: обе правки в истории, действующая — последняя."""
    await planning_client.post(
        LOAD_URL, headers=auth_headers, json=_body("qs-c1", [_row(mass_g="100.000")])
    )
    await planning_client.post(
        LOAD_URL, headers=auth_headers, json=_body("qs-c2", [_row(mass_g="200.000")])
    )
    current = await planning_client.get(
        "/api/v1/fin-plan/declared-inputs/current", headers=auth_headers
    )
    items = current.json()["items"]
    assert len(items) == 1
    assert items[0]["mass_g"] == "200.000"
    audit = await planning_client.get(
        "/api/v1/fin-plan/declared-inputs/audit", headers=auth_headers
    )
    assert audit.json()["total"] == 2


# --- US4: откат ------------------------------------------------------------------------------


async def test_revert_returns_previous_absolute_and_keeps_history(
    planning_client, auth_headers, seeded
) -> None:
    first = await planning_client.post(
        LOAD_URL, headers=auth_headers, json=_body("qs-1", [_row(mass_g="500.000")])
    )
    correction = await planning_client.post(
        LOAD_URL, headers=auth_headers, json=_body("qs-2", [_row(mass_g="2500.000")])
    )
    assert correction.status_code == 200
    revert = await planning_client.post(
        LOAD_URL,
        headers=auth_headers,
        json=_body(
            "qs-3",
            [_row(mass_g="500.000", external_ref="отмена письма №58")],
            reverts_batch_id=first.json()["batch_id"],
        ),
    )
    assert revert.status_code == 200, revert.text

    current = await planning_client.get(
        "/api/v1/fin-plan/declared-inputs/current", headers=auth_headers
    )
    assert current.json()["items"][0]["mass_g"] == "500.000"

    audit = await planning_client.get(
        "/api/v1/fin-plan/declared-inputs/audit",
        headers=auth_headers,
        params={"period": PERIOD},
    )
    items = audit.json()["items"]  # свежие первыми
    assert len(items) == 3
    newest = items[0]
    assert newest["reverts_batch_id"] == first.json()["batch_id"]
    assert newest["old_mass_g"] == "2500.000"
    assert newest["new_mass_g"] == "500.000"

    # История цела: исходная корректировка не изменена.
    sessionmaker = seeded
    async with sessionmaker() as session:
        original = (
            await session.execute(
                select(DeclaredInputRow).where(DeclaredInputRow.batch_id == first.json()["batch_id"])
            )
        ).scalar_one()
        assert original.mass_g == Decimal("500.000")


# --- регресс волны правок (гейт review, Круг 1) ---------------------------------------------


async def test_integrity_reject_advises_same_request_not_new_key(
    planning_client, auth_headers, seeded, monkeypatch
) -> None:
    """SF-2 (бэклог 019, круг 2): ветка IntegrityError без различимого победителя —
    совет обязан вести по идемпотентному пути: «повторите ТОТ ЖЕ запрос», потому что
    при записанной пачке повтор даёт идемпотентный ответ. «Новый ключ отправки»
    плодил бы дублирующие версии одного документа.

    Источник IntegrityError — настоящий: UNIQUE `client_ref` нарушен СУБД (строка
    уже в БД); видимость победителя для повтора скрыта патчем `find_batch_by_client_ref`
    — это и есть «гонка, где повторное чтение победителя ничего не нашло».
    """
    from app.declared_inputs import writer

    async with seeded() as session:
        session.add(
            DeclaredInputBatch(
                client_ref="qs-sf2",
                row_count=1,
                status="accepted",
                loaded_at=datetime(2026, 11, 20, 10, 0),
                loaded_by="op@karatov.co",
            )
        )
        await session.commit()

    async def _invisible(session, client_ref):
        return None

    monkeypatch.setattr(writer, "find_batch_by_client_ref", _invisible)

    response = await planning_client.post(
        LOAD_URL, headers=auth_headers, json=_body("qs-sf2", [_row()])
    )

    assert response.status_code == 422, response.text
    detail = response.json()["detail"]
    assert "повторите тот же запрос" in detail
    assert "идемпотентен" in detail
    assert "новым ключом" not in detail, "старый совет SF-2 плодил бы дубли версий"
    # Отказ не тронул регистр: строк и аудита к сеянной партии не появилось.
    assert await _register_counts(seeded) == (1, 0, 0)


async def test_idempotent_repeat_with_short_mass_notation(
    planning_client, auth_headers, seeded
) -> None:
    """M1: масса короче 3 знаков легальна («1500.5», допуск ≤3); побайтно тот же
    повтор обязан быть идемпотентным ответом, а не ложным 409 — сличение численное
    (Decimal-равенство игнорирует хвостовые нули: «1500.500» == «1500.5»)."""
    document = _body("qs-m1", [_row(mass_g="1500.5")])
    first = await planning_client.post(LOAD_URL, headers=auth_headers, json=document)
    assert first.status_code == 200, first.text
    assert first.json()["created"] is True

    second = await planning_client.post(LOAD_URL, headers=auth_headers, json=document)
    assert second.status_code == 200, second.text
    assert second.json()["created"] is False
    assert second.json()["batch_id"] == first.json()["batch_id"]
    assert await _register_counts(seeded) == (1, 1, 1)

    # А вот ДРУГАЯ масса тем же ключом — по-прежнему конфликт.
    conflict = await planning_client.post(
        LOAD_URL, headers=auth_headers, json=_body("qs-m1", [_row(mass_g="700.5")])
    )
    assert conflict.status_code == 409
    assert conflict.json()["detail"]["code"] == "client_ref_conflict"


@pytest.mark.parametrize("bad_mass", ["NaN", "Infinity", "-Infinity"])
async def test_non_finite_mass_rejected(
    planning_client, auth_headers, seeded, bad_mass
) -> None:
    """S1: не-конечные Decimal — 422, не 500 и не тихое «Infinity» в регистре."""
    await _assert_rejected(
        planning_client,
        auth_headers,
        seeded,
        _body("qs-s1", [_row(mass_g=bad_mass)]),
        fragment="конечное число",
    )


# --- 032/П.1: метка формирования на пачке (REQ-1) -------------------------------------------


async def test_formation_mark_is_written_on_batch(
    planning_client, auth_headers, seeded
) -> None:
    """Пачка несёт метку (базис, слепок) — контекст экрана записи; строки
    независимы (Р-3 — свои ссылки), метка дублируется на заголовке для
    scoped-выдачи снимка (032/П.2)."""
    document = _body(
        "fm-001", [_row()], basis_batch_id=12, capture_id=43
    )
    response = await planning_client.post(LOAD_URL, headers=auth_headers, json=document)
    assert response.status_code == 200, response.text

    async with seeded() as session:
        batch = (await session.execute(select(DeclaredInputBatch))).scalar_one()
        assert batch.basis_batch_id == 12
        assert batch.capture_id == 43
        row = (await session.execute(select(DeclaredInputRow))).scalar_one()
        assert row.capture_id == 43 and row.load_batch_id == 12  # строки Р-3 как были


async def test_no_mark_writes_null_not_zero(planning_client, auth_headers, seeded) -> None:
    """Без метки колонки NULL (совместимость 019: пачки до 032, 032/П.5 — только
    аудит). NULL ≠ 0: «контекст не фиксировался», не «формирование без базиса»."""
    response = await planning_client.post(
        LOAD_URL, headers=auth_headers, json=_body("fm-002", [_row()])
    )
    assert response.status_code == 200, response.text
    async with seeded() as session:
        batch = (await session.execute(select(DeclaredInputBatch))).scalar_one()
        assert batch.basis_batch_id is None
        assert batch.capture_id is None


async def test_half_mark_is_rejected(planning_client, auth_headers, seeded) -> None:
    """Метка — ПАРА: полуметка (одна ссылка без другой) не имеет смысла и
    отвергается на приёме (422), регистр не тронут."""
    for extra in ({"basis_batch_id": 12}, {"capture_id": 43}):
        document = _body("fm-003", [_row()], **extra)
        await _assert_rejected(
            planning_client, auth_headers, seeded, document, fragment="обе ссылки или ни одной"
        )


async def test_mark_with_unknown_operand_is_rejected(
    planning_client, auth_headers, seeded
) -> None:
    """Ссылки метки обязаны существовать: 422 поимённо (как у строк Р-3)."""
    for extra in (
        {"basis_batch_id": 999, "capture_id": 43},
        {"basis_batch_id": 12, "capture_id": 999},
    ):
        document = _body("fm-004", [_row()], **extra)
        await _assert_rejected(
            planning_client, auth_headers, seeded, document, fragment="не существует"
        )


async def test_mark_with_hidden_capture_is_rejected(
    planning_client, auth_headers, seeded
) -> None:
    """Метка на вычищенный слепок — 422 (load_capture: операнд мёртв); метка не
    может вести в формирование от скрытых строк."""
    await _add_capture(
        seeded, 46, grain="detail", as_of=datetime(2026, 11, 18, 6, 0, 0),
        rows_purged_at=datetime(2026, 11, 19, 3, 0, 0),
    )
    document = _body("fm-005", [_row()], basis_batch_id=12, capture_id=46)
    await _assert_rejected(
        planning_client, auth_headers, seeded, document, fragment="скрыты очисткой"
    )


async def test_idempotent_repeat_with_mark(planning_client, auth_headers, seeded) -> None:
    """Повтор той же пачки (тот же client_ref, тело и метка) — идемпотентный
    ответ записанной пачкой: метка не ломает контракт 019/027."""
    document = _body("fm-006", [_row()], basis_batch_id=12, capture_id=43)
    first = await planning_client.post(LOAD_URL, headers=auth_headers, json=document)
    assert first.status_code == 200 and first.json()["created"] is True
    second = await planning_client.post(LOAD_URL, headers=auth_headers, json=document)
    assert second.status_code == 200 and second.json()["created"] is False
    assert second.json()["batch_id"] == first.json()["batch_id"]
    assert await _register_counts(seeded) == (1, 1, 1)

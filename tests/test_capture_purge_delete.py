"""Явное удаление версии целиком (F8.2, US2) — отклонение от §9 контракта владельца.

Ретенция удаляет строки по истечению срока и метаданные СОХРАНЯЕТ. Здесь удаляется версия,
которой не должно было существовать (ошибочная или тестовая публикация), и метаданные
исчезают вместе со строками: для такой версии они не свидетельство, а действующий дефект —
версия продолжает отвечать на «последняя заданной гранулярности» неправильным ответом.

Ровно этим на боевом контуре чистятся пять синтетических захватов приёмки F8.1: они внутри
лимитов 60/6, поэтому ретенция не уберёт их НИКОГДА.

Проверки, без которых операция была бы опасна:
  - `409` на закреплённой версии — и отказ ДО любых изменений;
  - `DELETE` без подтверждения — предпросмотр, а не удаление;
  - характеристики удалённой версии восстановимы из журнала: после операции это
    единственный след того, что она существовала.
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.capture.models import (
    ACTION_CANDIDATE,
    ACTION_VERSION_DELETED,
    GRAIN_DETAIL,
    GRAIN_SUMMARY,
    MODE_DRY,
    MODE_REAL,
    OPERATION_DELETE_VERSION,
    PIN_SOURCE_DECLARED_INPUT,
    PIN_SOURCE_LOAD_BATCH,
    PinnedRef,
)
from app.capture.retention import pinned_references
from db.models import (
    CaptureBatch,
    CapturePurgeItem,
    CapturePurgeRun,
    CaptureRow,
    DeclaredInputBatch,
    DeclaredInputRow,
    LoadBatch,
)
from tests.fixtures_capture import (
    pin_by_declared_input,
    pin_version,
    registry_snapshot,
    seed_versions,
)

BATCHES_URL = "/api/v1/fin-plan/capture/batches"
RETENTION_URL = "/api/v1/fin-plan/capture/retention"
ROWS_URL = "/api/v1/fin-plan/capture/batches/rows"


def _delete_url(capture_id: int) -> str:
    return f"{BATCHES_URL}/{capture_id}"


@pytest.fixture
async def session(planning_sessionmaker):
    async with planning_sessionmaker() as db_session:
        yield db_session


async def _count(session, model, *where) -> int:
    return int(await session.scalar(select(func.count()).select_from(model).where(*where)) or 0)


async def test_version_disappears_entirely(planning_client, auth_headers, session) -> None:
    """SC-008: исчезают и строки, и метаданные; версии нет ни в списке, ни по идентификатору."""
    ids = await seed_versions(session, 3, GRAIN_SUMMARY, rows_each=6)
    victim = ids[1]

    response = await planning_client.delete(
        _delete_url(victim), headers=auth_headers, params={"confirm": True}
    )

    assert response.status_code == 200, response.text
    report = response.json()
    assert report["operation"] == OPERATION_DELETE_VERSION
    assert report["mode"] == MODE_REAL
    assert report["versions_purged"] == 1
    assert report["rows_deleted"] == 6
    assert [item["action"] for item in report["items"]] == [ACTION_VERSION_DELETED]
    # Лимитов у этой операции нет — правила не применялось, было решение человека.
    assert "limits" not in report

    assert await session.get(CaptureBatch, victim) is None
    assert await _count(session, CaptureRow, CaptureRow.capture_id == victim) == 0
    assert await _count(session, CaptureBatch) == 2

    listing = await planning_client.get(BATCHES_URL, headers=auth_headers)
    assert victim not in {item["capture_id"] for item in listing.json()["items"]}
    rows = await planning_client.get(ROWS_URL, headers=auth_headers, params={"capture_id": victim})
    assert rows.status_code == 404


async def test_latest_falls_back_to_the_previous_version(
    planning_client, auth_headers, session
) -> None:
    """US2 сценарий 2: удалили «последнюю» — последней становится предыдущая, а не отказ."""
    weekly = await seed_versions(
        session, 2, GRAIN_DETAIL, rows_each=4, first_as_of=datetime(2026, 3, 1, 3, 0)
    )
    newest, previous = weekly[1], weekly[0]

    before = await planning_client.get(
        ROWS_URL, headers=auth_headers, params={"grain": GRAIN_DETAIL}
    )
    assert before.json()["capture_id"] == newest

    await planning_client.delete(
        _delete_url(newest), headers=auth_headers, params={"confirm": True}
    )

    after = await planning_client.get(
        ROWS_URL, headers=auth_headers, params={"grain": GRAIN_DETAIL}
    )
    assert after.status_code == 200
    assert after.json()["capture_id"] == previous
    assert after.json()["total"] == 4


async def test_pinned_version_cannot_be_deleted(planning_client, auth_headers, session) -> None:
    """SC-003 (вторая половина): `409`, перечисление ссылок, и НИ ОДНОГО изменения.

    Закреплённость защищает версию и от явного удаления, а не только от ретенции: ссылка
    означает, что действующий результат выведен из этой версии.
    """
    ids = await seed_versions(session, 2, GRAIN_SUMMARY, rows_each=5)
    victim = ids[0]
    load_batch_ids = await pin_version(session, victim, count=2)
    snapshot = await registry_snapshot(session)

    response = await planning_client.delete(
        _delete_url(victim), headers=auth_headers, params={"confirm": True}
    )

    assert response.status_code == 409, response.text
    detail = response.json()["detail"]
    assert detail["error"] == "capture_pinned"
    assert detail["capture_id"] == victim
    # Источник в каждой ссылке (бэклог 021, окно 024): id без источника лгал —
    # числовое совпадение id из двух таблиц читалось бы как одна загрузка дважды.
    assert detail["pinned_refs"] == [
        {"source": "load_batch", "id": i} for i in load_batch_ids
    ]
    assert await registry_snapshot(session) == snapshot
    # Прогон не состоялся, поэтому и записи о нём нет: журнал фиксирует прогоны.
    assert await _count(session, CapturePurgeRun) == 0


async def test_declared_input_pinned_version_cannot_be_deleted(
    planning_client, auth_headers, session
) -> None:
    """Ш6.2 (ОВ2): 409-цепочка одна для всех источников пиннинга — строка регистра
    входов держит версию так же, как загрузка плана. Ссылка Р-3 означает: из этого
    слепка считался остаток согласованной правки, удалять версию из-под неё нельзя.
    """
    ids = await seed_versions(session, 2, GRAIN_SUMMARY, rows_each=5)
    victim = ids[0]
    batch_ids = await pin_by_declared_input(session, victim)
    snapshot = await registry_snapshot(session)

    response = await planning_client.delete(
        _delete_url(victim), headers=auth_headers, params={"confirm": True}
    )

    assert response.status_code == 409, response.text
    detail = response.json()["detail"]
    assert detail["error"] == "capture_pinned"
    assert detail["capture_id"] == victim
    # Источник различён (окно 024, бэклог 021): партии регистра входов названы
    # своим источником, а не числятся «загрузками плана» смешанным полем (ОВ1).
    assert detail["pinned_refs"] == [
        {"source": "declared_input", "id": i} for i in batch_ids
    ]
    assert await registry_snapshot(session) == snapshot
    # Прогон не состоялся, поэтому и записи о нём нет: журнал фиксирует прогоны.
    assert await _count(session, CapturePurgeRun) == 0


async def test_numeric_id_coincidence_keeps_both_pinned_sources(
    planning_client, auth_headers, session
) -> None:
    """Дубль-кейс (бэклог 021, окно 024): id загрузки плана и id партии входов СОВПАЛИ
    числом — закрепителей всё равно ДВА, и HTTP-отчёт 409 различает их источником.

    Прежний смешанный кортеж значений читался бы как одна ссылка, записанная дважды
    (или как две «загрузки плана», одна из которых — партия входов): `len()` отчёта
    и текст 409 обязаны называть источники, а не только числа.
    """
    ids = await seed_versions(session, 2, GRAIN_SUMMARY, rows_each=5)
    victim = ids[0]
    session.add(
        LoadBatch(
            id=501,
            loaded_at=datetime(2026, 10, 1, 8, 0),
            loaded_by="operator@karatov.co",
            source_file="ФинПланГод26.xlsx",
            param_year=2026,
            param_plan_kind="Годовой",
            row_count=420,
            status="succeeded",
            capture_id=victim,
            mapping_version="v1",
        )
    )
    basis = LoadBatch(
        loaded_at=datetime(2026, 10, 2, 8, 0),
        loaded_by="operator@karatov.co",
        source_file="ФинПланОп26.xlsx",
        param_year=2026,
        param_plan_kind="Оперативный",
        row_count=10,
        status="succeeded",
        capture_id=None,  # базис партии сам ничего не пиннит — изолируем один источник
        mapping_version="v1",
    )
    session.add(basis)
    await session.flush()
    session.add(
        DeclaredInputBatch(
            id=501,  # числовое совпадение с загрузкой плана №501 — весь смысл кейса
            client_ref="coincidence-501",
            row_count=1,
            status="accepted",
            loaded_at=datetime(2026, 10, 3, 9, 0),
            loaded_by="operator@karatov.co",
        )
    )
    session.add(
        DeclaredInputRow(
            batch_id=501,
            row_no=1,
            period=date(2026, 12, 1),
            request_period=date(2026, 12, 1),
            direction_code="Розница",
            analytic_group_code="00001",
            mass_g=Decimal("1500.000"),
            origin="manual",
            capture_id=victim,
            load_batch_id=basis.id,
        )
    )
    await session.commit()

    references = await pinned_references(session, [victim])
    assert references[victim] == (
        PinnedRef(source=PIN_SOURCE_LOAD_BATCH, id=501),
        PinnedRef(source=PIN_SOURCE_DECLARED_INPUT, id=501),
    ), "числовое совпадение id не схлопывает два закрепителя в один"

    response = await planning_client.delete(
        _delete_url(victim), headers=auth_headers, params={"confirm": True}
    )

    assert response.status_code == 409, response.text
    detail = response.json()["detail"]
    assert detail["pinned_refs"] == [
        {"source": PIN_SOURCE_LOAD_BATCH, "id": 501},
        {"source": PIN_SOURCE_DECLARED_INPUT, "id": 501},
    ]
    # Человекочитаемая часть 409 называет оба источника: оператору видно, кто держит.
    assert "загрузка плана №501" in detail["message"]
    assert "партия входов №501" in detail["message"]


async def test_delete_version_run_carries_null_limits(
    planning_client, auth_headers, session
) -> None:
    """Ш6.2/REQ-3: у явного удаления правила нет — все три лимита NULL, включая balances."""
    ids = await seed_versions(session, 2, GRAIN_SUMMARY, rows_each=4)

    await planning_client.delete(
        _delete_url(ids[0]), headers=auth_headers, params={"confirm": True}
    )

    run = (await session.execute(select(CapturePurgeRun))).scalars().one()
    assert (run.summary_limit, run.detail_limit, run.balances_limit) == (None, None, None)


async def test_delete_without_confirmation_is_a_preview(
    planning_client, auth_headers, session
) -> None:
    """FR-016 в применении к явному удалению: забытый параметр не удаляет данные.

    `DELETE`, который по умолчанию не удаляет, нетипичен для HTTP, и это осознанная плата:
    операция необратима, а опечатка в идентификаторе даёт валидный запрос на НЕ ТУ версию.
    """
    ids = await seed_versions(session, 2, GRAIN_SUMMARY, rows_each=5)
    snapshot = await registry_snapshot(session)

    response = await planning_client.delete(_delete_url(ids[0]), headers=auth_headers)

    assert response.status_code == 200, response.text
    report = response.json()
    assert report["mode"] == MODE_DRY
    assert [item["action"] for item in report["items"]] == [ACTION_CANDIDATE]
    assert report["items"][0]["rows_planned"] == 5
    assert report["rows_deleted"] == 0
    assert await registry_snapshot(session) == snapshot


async def test_journal_keeps_the_only_trace_of_a_deleted_version(
    planning_client, auth_headers, session
) -> None:
    """FR-012: после удаления метаданных журнал — единственный след существования версии."""
    ids = await seed_versions(session, 2, GRAIN_DETAIL, rows_each=4)
    victim = ids[0]
    original = (await registry_snapshot(session))["versions"][victim]

    await planning_client.delete(
        _delete_url(victim), headers=auth_headers, params={"confirm": True}
    )

    item = (
        await session.execute(
            select(CapturePurgeItem).where(CapturePurgeItem.capture_id == victim)
        )
    ).scalar_one()
    assert item.grain == original["grain"]
    # `as_of` сверяется ПО ЗНАЧЕНИЮ, а не по типу: это фактически идентичность версии, и
    # после удаления метаданных журнал — единственное место, где она осталась.
    assert item.as_of == original["as_of"]
    assert item.row_count == original["row_count"]
    assert item.checksum_qty_pcs == original["checksum_qty_pcs"]
    assert item.checksum_mass_g == original["checksum_mass_g"]
    assert item.fingerprint == original["fingerprint"]
    assert item.action == ACTION_VERSION_DELETED
    assert item.rows_deleted == 4
    # Самой версии больше нет, а свидетельство есть.
    assert await session.get(CaptureBatch, victim) is None


async def test_deleted_version_with_mass_fine_transfers_its_checksum_to_the_audit(
    planning_client, auth_headers, session
) -> None:
    """FR-009 (ADR-0006, поправка 2): без правки `purge._item_values` эта колонка молча
    заполнилась бы `NULL`, даже когда версия несла заполненную меру."""
    from decimal import Decimal

    ids = await seed_versions(
        session, 2, GRAIN_DETAIL, rows_each=4, mass_fine_g_each=Decimal("1.250")
    )
    victim = ids[0]
    original = (await registry_snapshot(session))["versions"][victim]
    assert original["checksum_mass_fine_g"] == Decimal("5.000")  # 4 * 1.250 — версия НЕСЁТ меру

    await planning_client.delete(
        _delete_url(victim), headers=auth_headers, params={"confirm": True}
    )

    item = (
        await session.execute(
            select(CapturePurgeItem).where(CapturePurgeItem.capture_id == victim)
        )
    ).scalar_one()
    assert item.checksum_mass_fine_g == original["checksum_mass_fine_g"]


async def test_deleted_version_without_mass_fine_transfers_null_not_zero(
    planning_client, auth_headers, session
) -> None:
    """Версия БЕЗ меры (по умолчанию, как существующие боевые версии) — аудит несёт `NULL`,
    а не `0`, и удаление не падает."""
    ids = await seed_versions(session, 2, GRAIN_DETAIL, rows_each=4)  # mass_fine_g_each=None
    victim = ids[0]

    response = await planning_client.delete(
        _delete_url(victim), headers=auth_headers, params={"confirm": True}
    )
    assert response.status_code == 200

    item = (
        await session.execute(
            select(CapturePurgeItem).where(CapturePurgeItem.capture_id == victim)
        )
    ).scalar_one()
    assert item.checksum_mass_fine_g is None


async def test_deleting_an_already_purged_version_keeps_earlier_journal_records(
    planning_client, auth_headers, session
) -> None:
    """Edge case: удаление уже очищенной версии допустимо, и прежние записи не стираются.

    Иначе явное удаление стирало бы свидетельство о СОБСТВЕННОЙ ретенции — то есть ровно
    то, что принцип III велит сохранять.
    """
    ids = await seed_versions(session, 61, GRAIN_SUMMARY, rows_each=3)
    victim = ids[0]
    await planning_client.post(RETENTION_URL, headers=auth_headers, json={"confirm": True})
    batch = await session.get(CaptureBatch, victim)
    await session.refresh(batch)
    assert batch.rows_purged_at is not None

    response = await planning_client.delete(
        _delete_url(victim), headers=auth_headers, params={"confirm": True}
    )

    assert response.status_code == 200
    assert response.json()["rows_deleted"] == 0, "строк уже не было"
    # Сессия теста уже держала эту версию в кеше идентичности после `refresh` выше, и
    # `get` вернул бы устаревший объект, а не то, что лежит в БД. Проверяем состояние БД.
    session.expunge_all()
    assert await _count(session, CaptureBatch, CaptureBatch.capture_id == victim) == 0
    # Две позиции на эту версию: ретенция и удаление. Первая уцелела.
    items = (
        await session.execute(
            select(CapturePurgeItem)
            .where(CapturePurgeItem.capture_id == victim)
            .order_by(CapturePurgeItem.run_id)
        )
    ).scalars()
    assert [item.action for item in items] == ["rows_purged", ACTION_VERSION_DELETED]


async def test_missing_version_is_404(planning_client, auth_headers, session) -> None:
    """Несуществующий идентификатор — отказ, а не тихий успех «удалять было нечего»."""
    await seed_versions(session, 1, GRAIN_SUMMARY, rows_each=2)

    response = await planning_client.delete(
        _delete_url(999), headers=auth_headers, params={"confirm": True}
    )

    assert response.status_code == 404
    assert await _count(session, CapturePurgeRun) == 0


async def test_deletion_by_filter_is_not_supported(planning_client, auth_headers, session) -> None:
    """FR-020: маршрута удаления без идентификатора нет вовсе.

    У необратимой операции не может быть широкого действия по умолчанию, поэтому проверяется
    не сообщение об ошибке, а отсутствие самого маршрута.
    """
    await seed_versions(session, 3, GRAIN_SUMMARY, rows_each=2)
    snapshot = await registry_snapshot(session)

    for url in (BATCHES_URL, f"{BATCHES_URL}?grain={GRAIN_SUMMARY}", f"{BATCHES_URL}/"):
        response = await planning_client.delete(url, headers=auth_headers)
        assert response.status_code in (404, 405), f"{url} → {response.status_code}"

    assert await registry_snapshot(session) == snapshot
    assert await _count(session, CaptureBatch) == 3


async def test_invalid_chunk_size_is_rejected(planning_client, auth_headers, session) -> None:
    ids = await seed_versions(session, 1, GRAIN_SUMMARY, rows_each=2)
    snapshot = await registry_snapshot(session)

    response = await planning_client.delete(
        _delete_url(ids[0]), headers=auth_headers, params={"confirm": True, "chunk_rows": 0}
    )

    assert response.status_code == 422
    assert await registry_snapshot(session) == snapshot


async def test_purge_endpoints_require_a_service_token(
    planning_client, session
) -> None:
    """FR-030: без токена — 401, без кода сервиса в claim — 403, и НИЧЕГО не удалено.

    Гард навешен на роутер (это проверяет `test_router_guards.py` по исходнику), но здесь
    проверяется наблюдаемое поведение обеих новых точек: у деструктивной операции цена
    ошибки в защите несопоставима с ценой лишнего теста.
    """
    from tests.conftest import make_token

    ids = await seed_versions(session, 62, GRAIN_SUMMARY, rows_each=3)
    snapshot = await registry_snapshot(session)
    foreign = {"Authorization": f"Bearer {make_token(services=['other_service'])}"}

    cases = (
        ("post", RETENTION_URL, None),
        ("delete", _delete_url(ids[0]), None),
    )
    for method, url, _ in cases:
        call = getattr(planning_client, method)
        assert (await call(url)).status_code == 401, url
        assert (await call(url, headers=foreign)).status_code == 403, url

    assert await registry_snapshot(session) == snapshot
    assert await _count(session, CapturePurgeRun) == 0, "отказ доступа — не прогон"

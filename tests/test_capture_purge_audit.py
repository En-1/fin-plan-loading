"""Журнал удалений (F8.2): что записано, когда и почему это записано ДО разрушения.

Принцип III конституции v1.2.0 требует аудировать факт удаления. Три проверки здесь
существеннее прочих, потому что каждая закрывает реализацию, которая «работает», но
нарушает требование:

  - **прогон, которому нечего удалять, тоже пишется** (SC-006). Без этой проверки
    реализация имеет полное право молча ничего не записать, и «ретенция запускалась
    каждую ночь» станет недоказуемым;
  - **характеристики версии попадают в журнал ДО удаления строк** (R-8). Проверяется на
    прерванном прогоне: если бы они писались в конце, разрушенная версия осталась бы без
    свидетельства о том, что в ней было;
  - **прерванный прогон не отдаёт потребителю неполный набор** (SC-007). Это поправка к
    первоначальному наброску владельца («признак в конце»), и без неё чтение возвращало бы
    часть строк молча, при объявленном `row_count` — то есть тихо неверные данные.
"""
from __future__ import annotations

from datetime import datetime

import pytest
from sqlalchemy import func, select

from app.capture import purge as purge_module
from app.capture.models import (
    ACTION_CANDIDATE,
    ACTION_ROWS_PURGED,
    ACTION_SKIPPED,
    GRAIN_SUMMARY,
    MODE_DRY,
    MODE_REAL,
    OPERATION_RETENTION,
    SKIP_REASON_PINNED,
    STATUS_PURGED,
    STATUS_PURGING,
)
from db.models import CaptureBatch, CapturePurgeItem, CapturePurgeRun, CaptureRow
from tests.fixtures_capture import pin_version, registry_snapshot, seed_versions

RETENTION_URL = "/api/v1/fin-plan/capture/retention"
ROWS_URL = "/api/v1/fin-plan/capture/batches/rows"
BATCHES_URL = "/api/v1/fin-plan/capture/batches"


@pytest.fixture
async def session(planning_sessionmaker):
    async with planning_sessionmaker() as db_session:
        yield db_session


async def _runs(session) -> list[CapturePurgeRun]:
    result = await session.execute(
        select(CapturePurgeRun).order_by(CapturePurgeRun.run_id)
    )
    return list(result.scalars())


async def _items(session, run_id: int) -> list[CapturePurgeItem]:
    result = await session.execute(
        select(CapturePurgeItem)
        .where(CapturePurgeItem.run_id == run_id)
        .order_by(CapturePurgeItem.capture_id)
    )
    return list(result.scalars())


async def test_run_with_nothing_to_delete_is_still_recorded(
    planning_client, auth_headers, session
) -> None:
    """SC-006: ноль удалённых строк — это тоже прогон, и он обязан быть в журнале.

    Без этой проверки реализация вправе не записать ничего, и на вопрос «запускалась ли
    ретенция в ночь на 12-е» ответа не будет.
    """
    await seed_versions(session, 5, GRAIN_SUMMARY, rows_each=4)

    response = await planning_client.post(RETENTION_URL, headers=auth_headers, json={"confirm": True})

    assert response.status_code == 200
    report = response.json()
    assert report["items"] == []
    assert report["versions_purged"] == 0
    assert report["rows_deleted"] == 0

    runs = await _runs(session)
    assert len(runs) == 1
    assert runs[0].operation == OPERATION_RETENTION
    assert runs[0].mode == MODE_REAL
    assert runs[0].finished_at is not None, "завершённый прогон обязан быть закрыт"
    assert (runs[0].versions_purged, runs[0].versions_skipped, runs[0].rows_deleted) == (0, 0, 0)
    # Ш6.2: применённый лимит balances фиксируется и при запросе без явных лимитов —
    # значение взято из настроек, но в журнале лежит ЗНАЧЕНИЕ, а не ссылка на них.
    assert runs[0].balances_limit == 6


async def test_run_records_applied_rule_by_value(planning_client, auth_headers, session) -> None:
    """Применённые лимиты хранятся ЗНАЧЕНИЯМИ: через полгода настройка будет уже другой.

    `balances_limit` — с Ш6.2 (бэклог 017): журнал отвечает «каким правилом сработал
    прогон» и для третьей гранулярности, а не только в HTTP-ответе момента.
    `sales_limit` — с F20 (миграция 0017): та же гарантия для четвёртой.
    """
    await seed_versions(session, 4, GRAIN_SUMMARY, rows_each=4)

    await planning_client.post(
        RETENTION_URL,
        headers=auth_headers,
        json={
            "summary_limit": 2,
            "detail_limit": 1,
            "balances_limit": 4,
            "sales_limit": 3,
            "chunk_rows": 7,
            "confirm": True,
        },
    )

    run = (await _runs(session))[0]
    assert (
        run.summary_limit,
        run.detail_limit,
        run.balances_limit,
        run.sales_limit,
        run.chunk_rows,
    ) == (
        2,
        1,
        4,
        3,
        7,
    )
    assert run.requested_by == "user@karatov.co", "автор — из токена, не из запроса"


async def test_item_preserves_version_characteristics(
    planning_client, auth_headers, session
) -> None:
    """Позиция журнала хранит характеристики версии — сверяем со снимком «до»."""
    daily = await seed_versions(session, 62, GRAIN_SUMMARY, rows_each=4)
    before = (await registry_snapshot(session))["versions"]

    await planning_client.post(RETENTION_URL, headers=auth_headers, json={"confirm": True})

    items = await _items(session, (await _runs(session))[0].run_id)
    assert [item.capture_id for item in items] == sorted(daily[:2])
    for item in items:
        original = before[item.capture_id]
        assert item.grain == original["grain"]
        assert item.as_of == original["as_of"]
        assert item.row_count == original["row_count"]
        assert item.checksum_qty_pcs == original["checksum_qty_pcs"]
        assert item.checksum_mass_g == original["checksum_mass_g"]
        assert item.checksum_mass_fine_g == original["checksum_mass_fine_g"]
        assert item.fingerprint == original["fingerprint"]
        assert item.action == ACTION_ROWS_PURGED
        assert item.rows_planned == item.rows_deleted == 4


async def test_item_preserves_a_filled_mass_fine_checksum(
    planning_client, auth_headers, session
) -> None:
    """FR-009 (ADR-0006, поправка 2) на пути РЕТЕНЦИИ, а не только явного удаления версии
    (см. `test_capture_purge_delete.py`) — оба пути пишут в один и тот же журнал."""
    from decimal import Decimal

    await seed_versions(
        session, 62, GRAIN_SUMMARY, rows_each=4, mass_fine_g_each=Decimal("0.750")
    )
    before = (await registry_snapshot(session))["versions"]

    await planning_client.post(RETENTION_URL, headers=auth_headers, json={"confirm": True})

    items = await _items(session, (await _runs(session))[0].run_id)
    assert items, "фикстура обязана порождать хотя бы одну очищенную версию"
    for item in items:
        original = before[item.capture_id]
        assert original["checksum_mass_fine_g"] == Decimal("3.000")  # 4 * 0.750
        assert item.checksum_mass_fine_g == original["checksum_mass_fine_g"]


async def test_skipped_version_is_recorded_with_reason(
    planning_client, auth_headers, session
) -> None:
    """FR-007: пропуск по закреплённости — запись в журнале, а не молчание."""
    daily = await seed_versions(session, 62, GRAIN_SUMMARY, rows_each=4)
    await pin_version(session, daily[0], count=3)

    await planning_client.post(RETENTION_URL, headers=auth_headers, json={"confirm": True})

    items = {item.capture_id: item for item in await _items(session, (await _runs(session))[0].run_id)}
    skipped = items[daily[0]]
    assert skipped.action == ACTION_SKIPPED
    assert skipped.skip_reason == SKIP_REASON_PINNED
    assert skipped.pinned_refs == 3
    assert skipped.rows_deleted == 0
    assert skipped.rows_planned == 4, "сколько строк удерживается — тоже часть свидетельства"


async def test_dry_run_writes_only_a_dry_record(planning_client, auth_headers, session) -> None:
    """Сухой прогон в журнале есть, но помечен `dry` — сверка «до/после» идёт по `real`.

    Запись нужна: «перед удалением смотрели предпросмотр» — тоже доказуемый факт.
    """
    await seed_versions(session, 62, GRAIN_SUMMARY, rows_each=4)
    snapshot = await registry_snapshot(session)

    await planning_client.post(RETENTION_URL, headers=auth_headers, json={})

    runs = await _runs(session)
    assert [run.mode for run in runs] == [MODE_DRY]
    assert [item.action for item in await _items(session, runs[0].run_id)] == [ACTION_CANDIDATE] * 2
    assert all(item.rows_deleted == 0 for item in await _items(session, runs[0].run_id))
    # Регистр не тронут: ни строк, ни состояний, ни признаков очистки.
    assert await registry_snapshot(session) == snapshot


async def test_interrupted_run_leaves_purging_and_is_finished_by_the_next(
    planning_client, auth_headers, session, monkeypatch
) -> None:
    """SC-007 — главная проверка поправки к наброску «признак в конце».

    Прогон падает между порциями. Требуется одновременно:

      1. версия осталась в состоянии `purging` с ЧАСТЬЮ строк;
      2. `rows_purged_at` НЕ выставлен (строки-то ещё есть);
      3. чтение строк версии даёт **пусто** — неполный набор потребителю не виден;
      4. запись прогона осталась незакрытой (`finished_at IS NULL`) — прерывание опознаваемо;
      5. позиция журнала уже содержит характеристики версии;
      6. следующий прогон дочищает версию НЕЗАВИСИМО от лимитов и выставляет признак.

    Состояние «признак выставлен, а строки есть» недостижимо ни в одной точке.
    """
    daily = await seed_versions(session, 61, GRAIN_SUMMARY, rows_each=10)
    victim = daily[0]

    calls = {"n": 0}

    async def _fail_midway(db_session, capture_id, *, chunk_rows):
        """Удалить ОДНУ порцию, зафиксировать её и упасть.

        Подменяется весь цикл, а не размер порции: настоящий `delete_rows_in_chunks`
        доходит до предвычисленной границы независимо от размера порции — в этом и смысл
        его завершаемости. Эмулируется именно обрыв между порциями.
        """
        from sqlalchemy import delete as _delete

        calls["n"] += 1
        await db_session.execute(
            _delete(CaptureRow).where(CaptureRow.capture_id == capture_id, CaptureRow.row_no <= 4)
        )
        await db_session.commit()
        raise RuntimeError("обрыв прогона")

    monkeypatch.setattr(purge_module, "delete_rows_in_chunks", _fail_midway)
    with pytest.raises(RuntimeError):
        await planning_client.post(RETENTION_URL, headers=auth_headers, json={"confirm": True})
    monkeypatch.undo()
    assert calls["n"] == 1

    batch = await session.get(CaptureBatch, victim)
    await session.refresh(batch)
    assert batch.status == STATUS_PURGING
    assert batch.rows_purged_at is None, "признак не может быть выставлен при живых строках"
    remaining = await session.scalar(
        select(func.count()).select_from(CaptureRow).where(CaptureRow.capture_id == victim)
    )
    assert 0 < remaining < 10, "часть строк удалена — ровно то состояние, которого боимся"

    # (3) потребитель неполного набора НЕ видит.
    read = await planning_client.get(
        ROWS_URL, headers=auth_headers, params={"capture_id": victim}
    )
    assert read.status_code == 200
    assert read.json()["items"] == []
    assert read.json()["total"] == 0

    # (4) и (5)
    run = (await _runs(session))[0]
    assert run.finished_at is None, "незакрытый прогон — признак прерывания"
    item = (await _items(session, run.run_id))[0]
    assert item.capture_id == victim
    assert item.row_count == 10 and item.fingerprint

    # (6) дочистка следующим прогоном — при лимите, который сам бы её не выбрал.
    report = await planning_client.post(
        RETENTION_URL, headers=auth_headers, json={"summary_limit": 999, "confirm": True}
    )
    assert report.status_code == 200
    resumed = report.json()["items"]
    assert [i["capture_id"] for i in resumed] == [victim]
    assert resumed[0]["resumed"] is True, "взята на дочистку, а не по лимиту"

    await session.refresh(batch)
    assert batch.status == STATUS_PURGED
    assert batch.rows_purged_at is not None
    assert (
        await session.scalar(
            select(func.count()).select_from(CaptureRow).where(CaptureRow.capture_id == victim)
        )
        == 0
    )
    # Метаданные версии целы — исчезли строки, а не свидетельство загрузки.
    assert batch.row_count == 10
    assert batch.checksum_qty_pcs is not None


async def test_purged_version_is_visible_with_its_marker(
    planning_client, auth_headers, session
) -> None:
    """Признак очистки виден в списке версий — иначе пустое чтение выглядит дефектом."""
    daily = await seed_versions(session, 61, GRAIN_SUMMARY, rows_each=4)
    await planning_client.post(RETENTION_URL, headers=auth_headers, json={"confirm": True})

    # Очищена самая СТАРАЯ версия, то есть последняя в порядке «от свежей к старым»:
    # из 61 версии она стоит на 61-м месте, отсюда смещение 60.
    response = await planning_client.get(
        BATCHES_URL, headers=auth_headers, params={"limit": 1, "offset": 60}
    )
    items = {item["capture_id"]: item for item in response.json()["items"]}
    assert set(items) == {daily[0]}
    purged = items[daily[0]]
    assert purged["status"] == STATUS_PURGED
    assert purged["rows_purged_at"] is not None
    assert purged["row_count"] == 4, "объявленное число строк остаётся прежним"
    assert purged["checksums"]["qty_pcs"] is not None


async def test_journal_survives_many_runs(planning_client, auth_headers, session) -> None:
    """Журнал только дописывается: нужна ИСТОРИЯ прогонов, а не последнее состояние."""
    await seed_versions(session, 64, GRAIN_SUMMARY, rows_each=2)

    for _ in range(3):
        await planning_client.post(RETENTION_URL, headers=auth_headers, json={"confirm": True})
    await planning_client.post(RETENTION_URL, headers=auth_headers, json={})

    runs = await _runs(session)
    assert len(runs) == 4, "каждый вызов — своя запись"
    assert [run.mode for run in runs] == [MODE_REAL] * 3 + [MODE_DRY]
    # Удалила только первая: дальше удалять нечего, но прогоны состоялись.
    assert [run.rows_deleted for run in runs] == [8, 0, 0, 0]


async def test_run_started_at_comes_from_the_database(
    planning_client, auth_headers, session
) -> None:
    """Время прогона ставит СУБД, а не приложение (принцип III, аудируемость)."""
    await seed_versions(session, 2, GRAIN_SUMMARY, rows_each=2)
    await planning_client.post(RETENTION_URL, headers=auth_headers, json={"confirm": True})

    run = (await _runs(session))[0]
    assert isinstance(run.started_at, datetime)
    assert run.finished_at >= run.started_at

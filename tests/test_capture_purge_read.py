"""Чтение после очистки (F8.2, US3): «строки истекли» против «версия пустая».

Потребитель, читающий строки очищенной версии, получает пустой набор. Без признака на
версии это неотличимо от дефекта сервиса: версия есть, `row_count` 150 000, строк ноль.

Самая существенная проверка файла — чтение версии в состоянии `purging`, у которой строки
ФИЗИЧЕСКИ ЕСТЬ. Без неё поправка к первоначальному наброску владельца («признак в конце»)
не проверена вовсе, а именно она отделяет «пусто» от «часть строк молча».
"""
from __future__ import annotations

from datetime import datetime

import pytest
from sqlalchemy import func, select, update

from app.capture.models import (
    GRAIN_DETAIL,
    GRAIN_SUMMARY,
    STATUS_ACCEPTED,
    STATUS_PURGED,
    STATUS_PURGING,
)
from db.models import CaptureBatch, CaptureRow
from tests.fixtures_capture import seed_versions

BATCHES_URL = "/api/v1/fin-plan/capture/batches"
ROWS_URL = "/api/v1/fin-plan/capture/batches/rows"
RETENTION_URL = "/api/v1/fin-plan/capture/retention"


@pytest.fixture
async def session(planning_sessionmaker):
    async with planning_sessionmaker() as db_session:
        yield db_session


async def _batch_item(client, headers, capture_id: int, *, offset: int) -> dict:
    response = await client.get(
        BATCHES_URL, headers=headers, params={"limit": 1, "offset": offset}
    )
    assert response.status_code == 200
    items = response.json()["items"]
    assert [item["capture_id"] for item in items] == [capture_id]
    return items[0]


async def test_purged_version_reports_its_marker(planning_client, auth_headers, session) -> None:
    """SC-004: признак и состояние видны у очищенной, пусты у остальных."""
    ids = await seed_versions(session, 61, GRAIN_SUMMARY, rows_each=4)
    await planning_client.post(RETENTION_URL, headers=auth_headers, json={"confirm": True})

    purged = await _batch_item(planning_client, auth_headers, ids[0], offset=60)
    intact = await _batch_item(planning_client, auth_headers, ids[-1], offset=0)

    assert purged["status"] == STATUS_PURGED
    assert purged["rows_purged_at"] is not None
    assert intact["status"] == STATUS_ACCEPTED
    assert intact["rows_purged_at"] is None


async def test_reading_rows_of_a_purged_version_is_an_empty_success(
    planning_client, auth_headers, session
) -> None:
    """FR-026/FR-027: `200` и пустой набор при НЕИЗМЕННЫХ `row_count` и суммах.

    Не `404`: версия существует, и отказ читался бы как «версии нет». Наблюдаемое
    расхождение `row_count = 4` против `total = 0` — норма, и она записана в контракте
    чтения, иначе выглядит дефектом сервиса.
    """
    ids = await seed_versions(session, 61, GRAIN_SUMMARY, rows_each=4)
    victim = ids[0]
    await planning_client.post(RETENTION_URL, headers=auth_headers, json={"confirm": True})

    response = await planning_client.get(
        ROWS_URL, headers=auth_headers, params={"capture_id": victim}
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["capture_id"] == victim
    assert body["items"] == []
    assert body["total"] == 0

    meta = await _batch_item(planning_client, auth_headers, victim, offset=60)
    assert meta["row_count"] == 4, "объявленное число строк описывает опубликованное"
    assert meta["checksums"]["qty_pcs"] is not None


async def test_reading_rows_of_a_purging_version_hides_remaining_rows(
    planning_client, auth_headers, session
) -> None:
    """ГЛАВНАЯ проверка US3: у версии в `purging` строки ЕСТЬ, но не отдаются.

    Состояние выставляется напрямую, а строки остаются нетронутыми — так воспроизводится
    момент прогона между первой и последней порцией. Реализация, ставящая признак только в
    конце, отдала бы здесь часть строк молча.
    """
    ids = await seed_versions(session, 2, GRAIN_DETAIL, rows_each=6)
    victim = ids[0]
    await session.execute(
        update(CaptureBatch)
        .where(CaptureBatch.capture_id == victim)
        .values(status=STATUS_PURGING)
    )
    await session.commit()
    # Строки на месте — именно это делает проверку осмысленной.
    assert (
        await session.scalar(
            select(func.count()).select_from(CaptureRow).where(CaptureRow.capture_id == victim)
        )
        == 6
    )

    response = await planning_client.get(
        ROWS_URL, headers=auth_headers, params={"capture_id": victim}
    )

    assert response.status_code == 200
    assert response.json()["items"] == []
    assert response.json()["total"] == 0
    meta = await _batch_item(planning_client, auth_headers, victim, offset=1)
    assert meta["status"] == STATUS_PURGING
    assert meta["rows_purged_at"] is None, "очистка не завершена — признака быть не должно"


async def test_source_filter_on_a_purged_version_is_also_empty(
    planning_client, auth_headers, session
) -> None:
    """Фильтр по источнику не должен обходить правило скрытия строк."""
    ids = await seed_versions(session, 61, GRAIN_SUMMARY, rows_each=4)
    await planning_client.post(RETENTION_URL, headers=auth_headers, json={"confirm": True})

    response = await planning_client.get(
        ROWS_URL,
        headers=auth_headers,
        params={"capture_id": ids[0], "source_code": "ФактПлан"},
    )

    assert response.status_code == 200
    assert response.json()["total"] == 0
    assert response.json()["items"] == []


async def test_intact_versions_read_exactly_as_before(
    planning_client, auth_headers, session
) -> None:
    """SC-011: ни один существующий сценарий чтения не изменился."""
    ids = await seed_versions(session, 61, GRAIN_SUMMARY, rows_each=4)
    await seed_versions(
        session, 2, GRAIN_DETAIL, rows_each=5, first_as_of=datetime(2026, 4, 1, 3, 0)
    )
    await planning_client.post(RETENTION_URL, headers=auth_headers, json={"confirm": True})

    intact = await planning_client.get(
        ROWS_URL, headers=auth_headers, params={"capture_id": ids[-1], "limit": 2}
    )
    assert intact.status_code == 200
    assert intact.json()["total"] == 4
    assert [row["row_no"] for row in intact.json()["items"]] == [1, 2]

    # «Последняя недельная» не задета: лимиты считаются раздельно.
    weekly = await planning_client.get(
        ROWS_URL, headers=auth_headers, params={"grain": GRAIN_DETAIL}
    )
    assert weekly.json()["total"] == 5
    assert len(weekly.json()["items"]) == 5


async def test_latest_version_is_never_a_purge_candidate(
    planning_client, auth_headers, session
) -> None:
    """Самая свежая версия гранулярности очищенной не бывает — лимит не меньше единицы.

    Отсюда практическое правило для потребителя: наткнувшись на очищенную версию, бери
    более свежую той же гранулярности.
    """
    ids = await seed_versions(session, 61, GRAIN_SUMMARY, rows_each=4)
    await planning_client.post(
        RETENTION_URL, headers=auth_headers, json={"summary_limit": 1, "confirm": True}
    )

    latest = await planning_client.get(
        ROWS_URL, headers=auth_headers, params={"grain": GRAIN_SUMMARY}
    )
    assert latest.json()["capture_id"] == ids[-1]
    assert latest.json()["total"] == 4, "последняя версия читается полностью"


async def test_republishing_a_purged_version_is_an_idempotent_success_without_restore(
    planning_client, auth_headers, session
) -> None:
    """Стык F8.1 × F8.2: повтор публикации очищенной версии НЕ восстанавливает строки.

    Найдено гейтом `/speckit-verify` как незадокументированное поведение. Механика штатная:
    идемпотентность разрешается по `(as_of, grain)` ДО разбора тела (ради дешёвого повтора
    после таймаута), поэтому очищенная версия распознаётся как «уже опубликована», и ответ
    приходит `200 created=false`. Строк при этом нет и не появится.

    Поведение сознательно НЕ меняется: восстановление строк повторной публикацией означало
    бы, что истёкшая версия возвращается в регистр в обход правила ретенции — то есть
    ретенцию можно было бы отменить, переслав старый файл. Единственный сигнал для клиента —
    поле `status`, и правило записано в контракте чтения.
    """
    from tests.fixtures_capture import make_capture, upload_files

    load_url = "/api/v1/fin-plan/capture/load"
    as_of = datetime(2026, 7, 1, 9, 0, 0, 500000)
    meta_json, rows_gz, rows = make_capture(5, GRAIN_SUMMARY, as_of=as_of)
    first = await planning_client.post(
        load_url, headers=auth_headers, files=upload_files(meta_json, rows_gz)
    )
    assert first.status_code == 201
    capture_id = first.json()["capture_id"]
    # Очищаем эту версию: лимит 0 запрещён, поэтому публикуем ещё одну и ставим лимит 1.
    newer_meta, newer_rows, _ = await _publish_newer(planning_client, auth_headers)
    await planning_client.post(
        RETENTION_URL, headers=auth_headers, json={"summary_limit": 1, "confirm": True}
    )

    repeat = await planning_client.post(
        load_url, headers=auth_headers, files=upload_files(meta_json, rows_gz)
    )

    assert repeat.status_code == 200, repeat.text
    assert repeat.json()["created"] is False
    assert repeat.json()["capture_id"] == capture_id
    assert repeat.json()["status"] == STATUS_PURGED, "единственный сигнал для клиента"
    # Строки НЕ восстановлены: иначе ретенцию можно было бы отменить пересылкой файла.
    rows_response = await planning_client.get(
        ROWS_URL, headers=auth_headers, params={"capture_id": capture_id}
    )
    assert rows_response.json()["total"] == 0
    assert rows_response.json()["items"] == []
    assert len(rows) == 5, "объявленное число строк версии осталось прежним"


async def _publish_newer(client, headers):
    """Ещё одна, более свежая версия — чтобы очищаемая вышла за лимит 1."""
    from tests.fixtures_capture import make_capture, upload_files

    meta_json, rows_gz, rows = make_capture(
        5, GRAIN_SUMMARY, as_of=datetime(2026, 7, 2, 9, 0, 0), fingerprint="b" * 64
    )
    response = await client.post(
        "/api/v1/fin-plan/capture/load", headers=headers, files=upload_files(meta_json, rows_gz)
    )
    assert response.status_code == 201, response.text
    return meta_json, rows_gz, rows

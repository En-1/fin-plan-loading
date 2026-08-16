"""Чтение регистра выборки (F8.1): выбор версии и постраничные строки.

Ключевая проверка файла — SC-005: объединение страниц совпадает с ОТПРАВЛЕННЫМ набором
**построчно**, а не как множество. Сравнение множеств пропустило бы и перестановку, и
дубли, и потерянную строку, компенсированную лишней, — то есть ровно те дефекты, ради
которых регистр и заводится.

Вторая проверка — что чтение действительно только чтение: состояние регистра до и после
серии запросов совпадает.
"""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.capture.models import GRAIN_DETAIL, GRAIN_SUMMARY
from db.models import CaptureBatch, CaptureRow
from tests.fixtures_capture import make_capture, upload_files

LOAD_URL = "/api/v1/fin-plan/capture/load"
BATCHES_URL = "/api/v1/fin-plan/capture/batches"
ROWS_URL = "/api/v1/fin-plan/capture/batches/rows"


async def _publish(client, headers, count: int, grain: str, *, as_of: datetime, fingerprint: str):
    meta_json, rows_gz, rows = make_capture(
        count, grain, as_of=as_of, fingerprint=fingerprint
    )
    response = await client.post(LOAD_URL, headers=headers, files=upload_files(meta_json, rows_gz))
    assert response.status_code == 201, response.text
    return response.json()["capture_id"], rows


@pytest.fixture
async def registry(planning_client, auth_headers):
    """Три версии: две суточные (разные моменты) и одна недельная — свежее всех."""
    daily_old, _ = await _publish(
        planning_client,
        auth_headers,
        20,
        GRAIN_SUMMARY,
        as_of=datetime(2026, 8, 13, 9, 0, 42, 100000),
        fingerprint="a" * 64,
    )
    daily_new, daily_rows = await _publish(
        planning_client,
        auth_headers,
        30,
        GRAIN_SUMMARY,
        as_of=datetime(2026, 8, 14, 9, 0, 42, 200000),
        fingerprint="b" * 64,
    )
    weekly, weekly_rows = await _publish(
        planning_client,
        auth_headers,
        25,
        GRAIN_DETAIL,
        as_of=datetime(2026, 8, 15, 9, 0, 42, 300000),
        fingerprint="c" * 64,
    )
    return {
        "daily_old": daily_old,
        "daily_new": daily_new,
        "weekly": weekly,
        "daily_rows": daily_rows,
        "weekly_rows": weekly_rows,
    }


async def _state(sessionmaker) -> tuple[int, int]:
    async with sessionmaker() as session:
        batches = await session.scalar(select(func.count()).select_from(CaptureBatch))
        rows = await session.scalar(select(func.count()).select_from(CaptureRow))
    return int(batches or 0), int(rows or 0)


# --- список версий ----------------------------------------------------------


async def test_versions_are_listed_newest_first(planning_client, auth_headers, registry) -> None:
    body = (await planning_client.get(BATCHES_URL, headers=auth_headers)).json()

    assert body["total"] == 3
    assert [item["capture_id"] for item in body["items"]] == [
        registry["weekly"],
        registry["daily_new"],
        registry["daily_old"],
    ]


async def test_version_summary_carries_audit_and_characteristics(
    planning_client, auth_headers, registry
) -> None:
    body = (await planning_client.get(BATCHES_URL, headers=auth_headers)).json()
    weekly = body["items"][0]

    assert weekly["grain"] == GRAIN_DETAIL
    assert weekly["row_count"] == 25
    assert weekly["status"] == "accepted"
    assert weekly["loaded_by"] == "user@karatov.co"
    assert weekly["fingerprint"] == "c" * 64
    assert Decimal(weekly["checksums"]["mass_g"]) > 0
    assert weekly["unknown_analytic_group_codes"] == []


async def test_latest_is_expressible(planning_client, auth_headers, registry) -> None:
    """Первая обязательная операция выбора версии (§8 контракта владельца)."""
    body = (await planning_client.get(f"{BATCHES_URL}?limit=1", headers=auth_headers)).json()
    assert [i["capture_id"] for i in body["items"]] == [registry["weekly"]]
    assert body["total"] == 3, "total считает подходящие версии, а не размер страницы"


async def test_latest_of_a_given_grain_is_expressible(
    planning_client, auth_headers, registry
) -> None:
    """Вторая обязательная операция: в недельный день нельзя отдавать detail вместо summary."""
    body = (
        await planning_client.get(
            f"{BATCHES_URL}?grain={GRAIN_SUMMARY}&limit=1", headers=auth_headers
        )
    ).json()
    assert [i["capture_id"] for i in body["items"]] == [registry["daily_new"]]
    assert body["total"] == 2


async def test_grain_filter_narrows_the_list(planning_client, auth_headers, registry) -> None:
    body = (
        await planning_client.get(f"{BATCHES_URL}?grain={GRAIN_DETAIL}", headers=auth_headers)
    ).json()
    assert [i["capture_id"] for i in body["items"]] == [registry["weekly"]]
    assert body["total"] == 1


async def test_unknown_grain_in_filter_is_rejected(planning_client, auth_headers) -> None:
    response = await planning_client.get(f"{BATCHES_URL}?grain=hourly", headers=auth_headers)
    assert response.status_code == 422


async def test_empty_registry_lists_nothing_without_failing(
    planning_client, auth_headers
) -> None:
    body = (await planning_client.get(BATCHES_URL, headers=auth_headers)).json()
    assert body == {"total": 0, "limit": 10, "offset": 0, "items": []}


# --- строки версии ----------------------------------------------------------


async def test_pages_reproduce_the_published_set_row_by_row(
    planning_client, auth_headers, registry
) -> None:
    """SC-005: не «столько же строк», а те же строки в том же порядке."""
    capture_id = registry["daily_new"]
    collected: list[dict] = []
    offset = 0
    while True:
        body = (
            await planning_client.get(
                f"{ROWS_URL}?capture_id={capture_id}&limit=7&offset={offset}",
                headers=auth_headers,
            )
        ).json()
        assert body["capture_id"] == capture_id
        collected.extend(body["items"])
        if len(collected) >= body["total"]:
            break
        offset += 7

    sent = registry["daily_rows"]
    assert len(collected) == len(sent)
    assert [row["row_no"] for row in collected] == list(range(1, len(sent) + 1))
    for got, expected in zip(collected, sent, strict=True):
        assert got["period"] == expected["period"]
        assert got["channel"] == expected["channel"]
        assert got["analytic_group_code"] == expected["analytic_group_code"]
        assert got["source_code"] == expected["source_code"]
        assert got["use_flag"] == (expected["use_flag"] == "1")
        assert Decimal(got["mass_g"]) == Decimal(expected["mass_g"])
        assert Decimal(got["qty_pcs"]) == Decimal(expected["qty_pcs"])


async def test_detail_rows_carry_the_weekly_fields(
    planning_client, auth_headers, registry
) -> None:
    body = (
        await planning_client.get(
            f"{ROWS_URL}?capture_id={registry['weekly']}&limit=3", headers=auth_headers
        )
    ).json()

    sent = registry["weekly_rows"]
    for got, expected in zip(body["items"], sent[:3], strict=True):
        assert got["request_ref"] == expected["request_ref"]
        assert got["plan_ref"] == expected["plan_ref"]
        assert got["cw_name"] == expected["cw_name"]
        assert got["plan_type_name"] == expected["plan_type_name"]


async def test_summary_rows_do_not_carry_weekly_fields_at_all(
    planning_client, auth_headers, registry
) -> None:
    """Не `null`, а отсутствие ключа: `null` читался бы как «поле есть, значение пустое»."""
    body = (
        await planning_client.get(
            f"{ROWS_URL}?capture_id={registry['daily_new']}&limit=2", headers=auth_headers
        )
    ).json()
    for row in body["items"]:
        assert "request_ref" not in row
        assert "plan_type_name" not in row


async def test_source_filter_narrows_both_items_and_total(
    planning_client, auth_headers, registry
) -> None:
    capture_id = registry["daily_new"]
    full = (
        await planning_client.get(f"{ROWS_URL}?capture_id={capture_id}", headers=auth_headers)
    ).json()
    filtered = (
        await planning_client.get(
            f"{ROWS_URL}?capture_id={capture_id}&source_code=ФактПлан", headers=auth_headers
        )
    ).json()

    assert 0 < filtered["total"] < full["total"]
    assert all(row["source_code"] == "ФактПлан" for row in filtered["items"])
    assert len(filtered["items"]) == filtered["total"]


async def test_last_page_returns_the_tail(planning_client, auth_headers, registry) -> None:
    capture_id = registry["daily_new"]
    body = (
        await planning_client.get(
            f"{ROWS_URL}?capture_id={capture_id}&limit=7&offset=28", headers=auth_headers
        )
    ).json()
    assert [row["row_no"] for row in body["items"]] == [29, 30]


async def test_offset_beyond_the_end_returns_empty_page_not_an_error(
    planning_client, auth_headers, registry
) -> None:
    body = (
        await planning_client.get(
            f"{ROWS_URL}?capture_id={registry['daily_new']}&offset=1000", headers=auth_headers
        )
    ).json()
    assert body["items"] == []
    assert body["total"] == 30


# --- разрешение версии ------------------------------------------------------


async def test_rows_without_capture_id_read_the_latest_version(
    planning_client, auth_headers, registry
) -> None:
    body = (await planning_client.get(ROWS_URL, headers=auth_headers)).json()
    assert body["capture_id"] == registry["weekly"]
    assert body["grain"] == GRAIN_DETAIL


async def test_rows_by_grain_read_the_latest_of_that_grain(
    planning_client, auth_headers, registry
) -> None:
    body = (
        await planning_client.get(f"{ROWS_URL}?grain={GRAIN_SUMMARY}", headers=auth_headers)
    ).json()
    assert body["capture_id"] == registry["daily_new"]
    assert body["grain"] == GRAIN_SUMMARY


async def test_pinned_version_survives_a_newer_publication(
    planning_client, auth_headers, registry
) -> None:
    """Резолв один раз, дальше явный `capture_id` — защита от смены версии между страницами."""
    capture_id = registry["daily_new"]
    first_page = (
        await planning_client.get(
            f"{ROWS_URL}?capture_id={capture_id}&limit=5", headers=auth_headers
        )
    ).json()

    await _publish(
        planning_client,
        auth_headers,
        11,
        GRAIN_SUMMARY,
        as_of=datetime(2026, 8, 16, 9, 0, 42, 400000),
        fingerprint="d" * 64,
    )

    second_page = (
        await planning_client.get(
            f"{ROWS_URL}?capture_id={capture_id}&limit=5&offset=5", headers=auth_headers
        )
    ).json()
    assert second_page["capture_id"] == first_page["capture_id"] == capture_id
    assert second_page["total"] == 30


async def test_missing_version_is_reported_before_reading_rows(
    planning_client, auth_headers, registry
) -> None:
    response = await planning_client.get(f"{ROWS_URL}?capture_id=9999", headers=auth_headers)
    assert response.status_code == 404


async def test_empty_registry_gives_404_not_an_empty_success(
    planning_client, auth_headers
) -> None:
    """Пустой успешный ответ неотличим от «версия есть, но пуста», а таких версий не бывает."""
    assert (await planning_client.get(ROWS_URL, headers=auth_headers)).status_code == 404


async def test_grain_without_any_version_gives_404(planning_client, auth_headers) -> None:
    """В регистре есть суточные версии, но ни одной недельной — это 404, а не пустая страница.

    Реальная ситуация первых шести дней недели: недельного захвата ещё нет. Потребитель
    обязан это увидеть, а не получить чужие строки или пустой успех.
    """
    await _publish(
        planning_client,
        auth_headers,
        5,
        GRAIN_SUMMARY,
        as_of=datetime(2026, 8, 14, 9, 0, 42, 200000),
        fingerprint="e" * 64,
    )

    response = await planning_client.get(f"{ROWS_URL}?grain={GRAIN_DETAIL}", headers=auth_headers)

    assert response.status_code == 404
    assert (
        await planning_client.get(f"{ROWS_URL}?grain={GRAIN_SUMMARY}", headers=auth_headers)
    ).status_code == 200


async def test_capture_id_with_conflicting_grain_is_rejected(
    planning_client, auth_headers, registry
) -> None:
    """Отдать «не то» молча хуже отказа: расхождение всплыло бы только на числах."""
    response = await planning_client.get(
        f"{ROWS_URL}?capture_id={registry['weekly']}&grain={GRAIN_SUMMARY}", headers=auth_headers
    )
    assert response.status_code == 422


# --- только чтение ----------------------------------------------------------


async def test_reading_never_changes_the_registry(
    planning_client, planning_sessionmaker, auth_headers, registry
) -> None:
    before = await _state(planning_sessionmaker)

    await planning_client.get(BATCHES_URL, headers=auth_headers)
    await planning_client.get(f"{BATCHES_URL}?grain={GRAIN_DETAIL}", headers=auth_headers)
    await planning_client.get(ROWS_URL, headers=auth_headers)
    await planning_client.get(
        f"{ROWS_URL}?capture_id={registry['daily_new']}&source_code=Остатки",
        headers=auth_headers,
    )
    await planning_client.get(f"{ROWS_URL}?capture_id=9999", headers=auth_headers)

    assert await _state(planning_sessionmaker) == before

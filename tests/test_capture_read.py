"""Чтение регистра выборки (F8.1): выбор версии и постраничные строки.

Ключевая проверка файла — SC-005: объединение страниц совпадает с ОТПРАВЛЕННЫМ набором
**построчно**, а не как множество. Сравнение множеств пропустило бы и перестановку, и
дубли, и потерянную строку, компенсированную лишней, — то есть ровно те дефекты, ради
которых регистр и заводится.

Вторая проверка — что чтение действительно только чтение: состояние регистра до и после
серии запросов совпадает.
"""
from __future__ import annotations

import json
from datetime import datetime
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.capture.models import GRAIN_BALANCES, GRAIN_DETAIL, GRAIN_SUMMARY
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


# --- F8.4: масса в чистоте ----------------------------------------------------


async def test_legacy_version_reports_mass_fine_as_null_everywhere(
    planning_client, auth_headers, registry
) -> None:
    """Версия БЕЗ меры (как существующие боевые версии, `registry` её не несёт вовсе):
    каждая строка отдаёт `mass_fine_g: null` (ключ ЕСТЬ), а версия — `checksums.mass_fine_g:
    null`, а не отсутствие поля."""
    rows_body = (
        await planning_client.get(
            f"{ROWS_URL}?capture_id={registry['daily_new']}&limit=5", headers=auth_headers
        )
    ).json()
    for row in rows_body["items"]:
        assert "mass_fine_g" in row
        assert row["mass_fine_g"] is None

    batches_body = (await planning_client.get(BATCHES_URL, headers=auth_headers)).json()
    weekly = next(i for i in batches_body["items"] if i["capture_id"] == registry["weekly"])
    assert weekly["checksums"]["mass_fine_g"] is None


async def test_partially_filled_mass_fine_distinguishes_value_from_null(
    planning_client, auth_headers
) -> None:
    """FR-010: тест ОТЛИЧАЕТ значение от NULL по каждой строке, а не только проверяет
    наличие поля в структуре ответа — на F11.1 ровно здесь был найден must_fix (мандат окна)."""
    meta_json, rows_gz, rows = make_capture(8, GRAIN_SUMMARY, mass_fine=True)
    published = await planning_client.post(
        LOAD_URL, headers=auth_headers, files=upload_files(meta_json, rows_gz)
    )
    assert published.status_code == 201, published.text
    capture_id = published.json()["capture_id"]
    assert any(r.get("mass_fine_g") == "" for r in rows), "фикстура обязана дать пустую строку"

    body = (
        await planning_client.get(
            f"{ROWS_URL}?capture_id={capture_id}&limit=8", headers=auth_headers
        )
    ).json()

    for got, expected in zip(body["items"], rows, strict=True):
        if expected.get("mass_fine_g"):
            assert got["mass_fine_g"] == expected["mass_fine_g"], (
                "значение обязано быть строкой числа, а не null и не отсутствием поля"
            )
        else:
            assert got["mass_fine_g"] is None, (
                "пустая ячейка — null, а НЕ строка «0» и не отсутствие ключа"
            )


async def test_batch_checksum_zero_differs_from_no_measure_at_all(
    planning_client, auth_headers
) -> None:
    """Edge case (spec.md): расширенный заголовок, но ВСЕ строки пусты — чексумма версии
    `"0.000"` (мера ЕСТЬ, просто ни одна строка её не несёт), а не `null` (меры нет вовсе)."""
    rows = [
        {**row, "mass_fine_g": ""}
        for row in make_capture(3, GRAIN_SUMMARY, mass_fine=True)[2]
    ]
    from app.capture.csv_reader import COLUMNS_SUMMARY_EXTENDED
    from tests.fixtures_capture import gzip_bytes, make_meta, rows_to_csv

    meta_json = json.dumps(make_meta(rows, GRAIN_SUMMARY, mass_fine=True))
    rows_gz = gzip_bytes(rows_to_csv(rows, GRAIN_SUMMARY, header=list(COLUMNS_SUMMARY_EXTENDED)))

    published = await planning_client.post(
        LOAD_URL, headers=auth_headers, files=upload_files(meta_json, rows_gz)
    )
    assert published.status_code == 201, published.text
    assert published.json()["checksums"]["mass_fine_g"] == "0.000"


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

# --- зерно balances (F17) ------------------------------------------------------------------


@pytest.fixture
async def balances_registry(planning_client, auth_headers):
    """Версия balances свежеe всех версий регистра — фильтр «последняя по зерну» различает."""
    daily, _ = await _publish(
        planning_client,
        auth_headers,
        5,
        GRAIN_SUMMARY,
        as_of=datetime(2026, 8, 14, 9, 0, 42, 100000),
        fingerprint="a" * 64,
    )
    balances, rows = await _publish(
        planning_client,
        auth_headers,
        6,
        GRAIN_BALANCES,
        as_of=datetime(2026, 11, 12, 6, 1, 17, 300000),
        fingerprint="c" * 64,
    )
    return {"daily": daily, "balances": balances, "rows": rows}


async def test_balances_rows_carry_only_grain_columns(
    planning_client, auth_headers, balances_registry
) -> None:
    """SC-006: 13 колонок зерна + row_no; отсутствующие на гранулярности ключи ОТСУТСТВУЮТ."""
    response = await planning_client.get(
        f"{ROWS_URL}?capture_id={balances_registry['balances']}", headers=auth_headers
    )
    assert response.status_code == 200
    body = response.json()
    assert body["grain"] == GRAIN_BALANCES
    assert body["total"] == 6

    expected_columns = {
        "row_no", "period", "source_code", "series_ref", "nomenclature_ref",
        "warehouse_ref", "warehouse_rest_ref", "wh_type", "wh_type_rest",
        "contract_type_d", "use_flag", "qty_pcs", "mass_g", "mass_fine_g",
    }
    for item in body["items"]:
        assert set(item) == expected_columns
        assert item["mass_fine_g"] is None  # мера не объявлена — null, не ноль
        for column in ("series_ref", "nomenclature_ref", "warehouse_ref", "warehouse_rest_ref"):
            assert item[column]  # ссылки всегда 32 hex (сентинел — тоже значение)


async def test_balances_row_with_null_wh_type_rest_is_distinguishable(
    planning_client, auth_headers, balances_registry
) -> None:
    """«Пути» без получателя: `wh_type_rest: null` — отличается и от значения, и от `''`."""
    rows = balances_registry["rows"]
    response = await planning_client.get(
        f"{ROWS_URL}?capture_id={balances_registry['balances']}", headers=auth_headers
    )
    items = response.json()["items"]
    # Фикстура: «Пути» (row_no % 3 == 1) идут без получателя — NULL, прочие несут значение.
    for row, item in zip(rows, items, strict=True):
        if row["wh_type_rest"] == "":
            assert item["wh_type_rest"] is None
        else:
            assert item["wh_type_rest"] == row["wh_type_rest"]


async def test_balances_latest_of_grain_filter(
    planning_client, auth_headers, balances_registry
) -> None:
    """«Последняя версия заданной гранулярности» — обязательная операция выбора (§8 контракта):
    balances свежее суточной, но фильтр по зерну возвращает именно версию balances."""
    response = await planning_client.get(
        f"{ROWS_URL}?grain={GRAIN_BALANCES}&limit=1", headers=auth_headers
    )
    assert response.status_code == 200
    body = response.json()
    assert body["capture_id"] == balances_registry["balances"]
    assert len(body["items"]) == 1

    listing = await planning_client.get(
        f"{BATCHES_URL}?grain={GRAIN_BALANCES}", headers=auth_headers
    )
    assert listing.status_code == 200
    listed = listing.json()["items"]
    assert [item["capture_id"] for item in listed] == [balances_registry["balances"]]
    assert listed[0]["checksums"]["mass_fine_g"] is None


async def test_balances_rows_keep_published_order(
    planning_client, auth_headers, balances_registry
) -> None:
    """Та же гарантия построчного порядка, что у существующих зерн: страницы == отправленный
    набор по порядку row_no (критерий приёмки соседей — сверка построчно)."""
    all_items = []
    offset = 0
    while True:
        response = await planning_client.get(
            f"{ROWS_URL}?capture_id={balances_registry['balances']}&limit=4&offset={offset}",
            headers=auth_headers,
        )
        body = response.json()
        all_items.extend(body["items"])
        offset += body["limit"]
        if offset >= body["total"]:
            break
    rows = balances_registry["rows"]
    assert [item["row_no"] for item in all_items] == list(range(1, len(rows) + 1))
    assert [Decimal(item["mass_g"]) for item in all_items] == [
        Decimal(row["mass_g"]) for row in rows
    ]


async def test_read_of_other_grain_version_rejects_balances_filter(
    planning_client, auth_headers, balances_registry
) -> None:
    """Запрос чужой версии с фильтром balances — 422, а не тихая подмена (SC-006)."""
    response = await planning_client.get(
        f"{ROWS_URL}?capture_id={balances_registry['daily']}&grain={GRAIN_BALANCES}",
        headers=auth_headers,
    )
    assert response.status_code == 422

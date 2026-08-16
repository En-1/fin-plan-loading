"""Нагрузочная проверка приёма захвата на недельном объёме (F8.1, US3).

⚠️ **Что этот файл доказывает, а что нет.** БД здесь — in-memory SQLite. У неё нет ни сети,
ни предела в 2099 параметров на запрос, ни журнала транзакций MS SQL, ни его блокировок.
Поэтому:

  - **доказывается**: путь приёма не разваливается на 150 тыс. строк — память ограничена
    порцией, чанкование корректно, все строки доезжают, транзакция цела, а отказ на
    середине по-прежнему не оставляет следа;
  - **НЕ доказывается**: сколько это займёт на боевой СУБД. Записывать здешнее время в
    контракт как «замер» было бы подлогом.

Авторитетный замер SC-007 снимается на развёрнутом контуре (`quickstart.md` §3). До него
цифра «10–30 с» обязательством не является — так и записано в спецификации.

Тесты помечены `slow` и в обычный прогон не входят: `pytest -m slow`.
"""
from __future__ import annotations

import json
import time
from datetime import datetime

import pytest
from sqlalchemy import func, select

from app.capture.csv_reader import CaptureRowReader
from app.capture.models import GRAIN_DETAIL
from db.models import CaptureBatch, CaptureRow
from tests.fixtures_capture import (
    gzip_bytes,
    make_capture,
    make_meta,
    make_rows,
    rows_to_csv,
    upload_files,
)

pytestmark = pytest.mark.slow

LOAD_URL = "/api/v1/fin-plan/capture/load"
ROWS_URL = "/api/v1/fin-plan/capture/batches/rows"

#: Границы недельного объёма по решению владельца (предусловие П-3). Контракт заказчика
#: §3 всё ещё называет 200–500 тыс. и противоречит собственному §7 — расхождение открыто
#: на его стороне и в объём этой фичи не входит.
VOLUMES = (50_000, 150_000)


def _report(label: str, rows: int, seconds: float) -> None:
    """Числа печатаются, а не только сравниваются: их переносят в спецификацию руками."""
    rate = rows / seconds if seconds else float("inf")
    print(f"\n[замер] {label}: {rows} строк за {seconds:.2f} с ({rate:,.0f} строк/с)")


@pytest.mark.parametrize("count", VOLUMES)
def test_parsing_throughput_without_a_database(count: int) -> None:
    """Пропускная способность НАШЕГО кода — единственное число, переносимое между СУБД.

    Разбор, валидация и сборка строк не зависят от хранилища, поэтому этот замер
    осмыслен и на хосте разработчика, и на боевом контуре.
    """
    rows = make_rows(count, GRAIN_DETAIL)
    payload = gzip_bytes(rows_to_csv(rows, GRAIN_DETAIL))

    import io

    started = time.perf_counter()
    reader = CaptureRowReader(io.BytesIO(payload), GRAIN_DETAIL)
    parsed = sum(len(chunk) for chunk in reader.chunks())
    elapsed = time.perf_counter() - started

    assert parsed == count
    assert reader.row_count == count
    _report(f"разбор+валидация {GRAIN_DETAIL}", count, elapsed)


@pytest.mark.parametrize("count", VOLUMES)
async def test_weekly_capture_is_published_whole(
    planning_client, planning_sessionmaker, auth_headers, count: int
) -> None:
    """Версия появляется целиком: ровно одна запись версии и ровно `count` строк."""
    meta_json, rows_gz, _ = make_capture(
        count, GRAIN_DETAIL, as_of=datetime(2026, 8, 15, 9, 0, 42, 500000)
    )

    started = time.perf_counter()
    response = await planning_client.post(
        LOAD_URL, headers=auth_headers, files=upload_files(meta_json, rows_gz)
    )
    elapsed = time.perf_counter() - started

    assert response.status_code == 201, response.text
    assert response.json()["row_count"] == count
    _report("полный приём через эндпоинт (SQLite, НЕ показатель для MS SQL)", count, elapsed)

    async with planning_sessionmaker() as session:
        batches = await session.scalar(select(func.count()).select_from(CaptureBatch))
        rows = await session.scalar(select(func.count()).select_from(CaptureRow))
    assert batches == 1
    assert rows == count


async def test_all_rows_are_readable_back_in_order(
    planning_client, auth_headers
) -> None:
    """SC-005 на объёме: постраничное чтение до конца воспроизводит набор построчно."""
    count = VOLUMES[0]
    meta_json, rows_gz, sent = make_capture(
        count, GRAIN_DETAIL, as_of=datetime(2026, 8, 15, 9, 0, 42, 600000)
    )
    published = await planning_client.post(
        LOAD_URL, headers=auth_headers, files=upload_files(meta_json, rows_gz)
    )
    capture_id = published.json()["capture_id"]

    seen: list[int] = []
    offset = 0
    while True:
        page = (
            await planning_client.get(
                f"{ROWS_URL}?capture_id={capture_id}&limit=1000&offset={offset}",
                headers=auth_headers,
            )
        ).json()
        if not page["items"]:
            break
        seen.extend(row["row_no"] for row in page["items"])
        offset += 1000

    assert seen == list(range(1, count + 1))
    # Выборочная построчная сверка: полное сравнение 50 тыс. словарей раздуло бы тест,
    # а порядок и полнота уже доказаны списком номеров выше.
    spot = (
        await planning_client.get(
            f"{ROWS_URL}?capture_id={capture_id}&limit=1&offset={count - 1}",
            headers=auth_headers,
        )
    ).json()["items"][0]
    assert spot["row_no"] == count
    assert spot["channel"] == sent[-1]["channel"]
    assert spot["request_ref"] == sent[-1]["request_ref"]


async def test_interrupted_publication_at_volume_leaves_nothing(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Дефект в самом хвосте 150 тыс. строк: к этому моменту в БД ушли десятки порций.

    Только откат транзакции не даёт им остаться. Это и есть проверка того, что порции —
    про память, а не про атомарность.
    """
    count = VOLUMES[1]
    rows = make_rows(count, GRAIN_DETAIL)
    meta_json = json.dumps(make_meta(rows, GRAIN_DETAIL))
    rows[count - 2]["mass_g"] = "битое значение"

    response = await planning_client.post(
        LOAD_URL,
        headers=auth_headers,
        files=upload_files(meta_json, gzip_bytes(rows_to_csv(rows, GRAIN_DETAIL))),
    )

    assert response.status_code == 422
    assert response.json()["detail"]["row"] == count - 1

    async with planning_sessionmaker() as session:
        batches = await session.scalar(select(func.count()).select_from(CaptureBatch))
        rows_left = await session.scalar(select(func.count()).select_from(CaptureRow))
    assert (batches, rows_left) == (0, 0), "частичной версии не должно остаться ни одной строкой"


async def test_repeat_of_a_weekly_capture_is_cheap(
    planning_client, auth_headers
) -> None:
    """Идемпотентный повтор не разбирает тело — ради этого идемпотентность и заводилась.

    Проверяем не только код ответа, но и что повтор заметно быстрее первичной публикации:
    иначе «дешёвый повтор» остался бы обещанием в документе.
    """
    count = VOLUMES[0]
    meta_json, rows_gz, _ = make_capture(
        count, GRAIN_DETAIL, as_of=datetime(2026, 8, 15, 9, 0, 42, 700000)
    )
    files = upload_files(meta_json, rows_gz)

    started = time.perf_counter()
    first = await planning_client.post(LOAD_URL, headers=auth_headers, files=files)
    first_elapsed = time.perf_counter() - started
    assert first.status_code == 201

    started = time.perf_counter()
    second = await planning_client.post(
        LOAD_URL, headers=auth_headers, files=upload_files(meta_json, rows_gz)
    )
    repeat_elapsed = time.perf_counter() - started

    assert second.status_code == 200
    assert second.json()["capture_id"] == first.json()["capture_id"]
    _report("первичная публикация", count, first_elapsed)
    _report("идемпотентный повтор", count, repeat_elapsed)
    assert repeat_elapsed < first_elapsed / 2, (
        "повтор обязан быть кратно дешевле: тело не должно разбираться вовсе"
    )

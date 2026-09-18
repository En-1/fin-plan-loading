"""Границы и завершаемость порционного удаления (F8.2) — БЫСТРЫЕ проверки.

Отдельный файл, а не раздел в `test_capture_purge_volume.py`, по замечанию ревью: там модульный
`pytestmark = pytest.mark.slow`, а `addopts = -m 'not slow'`, поэтому CI такие проверки не гоняет
НИКОГДА. Проверка инварианта «признак очистки выставлен ⇒ строк нет» обязана идти в каждом прогоне:
её нарушение — тихая потеря строк, а не деградация производительности.

Здесь сеются единицы строк. Нагрузочные проверки полноты и порционности на объёме недельной версии
остаются в `test_capture_purge_volume.py` под маркером `slow`.
"""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal

import pytest
from sqlalchemy import func, insert, select

from app.capture.models import GRAIN_DETAIL, STATUS_ACCEPTED
from app.capture.purge import delete_rows_in_chunks
from db.models import CaptureBatch, CaptureRow


@pytest.fixture
async def session(planning_sessionmaker):
    async with planning_sessionmaker() as db_session:
        yield db_session


async def _seed_version(session, rows: int, *, first_row_no: int = 1) -> int:
    """Версия с `rows` строками, нумерация с `first_row_no`."""
    batch = CaptureBatch(
        as_of=datetime(2026, 8, 8, 3, 15, 0),
        grain=GRAIN_DETAIL,
        fingerprint="f" * 64,
        row_count=rows,
        checksum_qty_pcs=Decimal(rows),
        checksum_mass_g=Decimal(rows) * Decimal("2.500"),
        status=STATUS_ACCEPTED,
        loaded_at=datetime(2026, 8, 8, 3, 20, 0),
        loaded_by="finplan-job@karatov.co",
    )
    session.add(batch)
    await session.flush()
    empty = bytes(16)
    await session.execute(
        insert(CaptureRow),
        [
            {
                "capture_id": batch.capture_id,
                "row_no": first_row_no + offset,
                "grain": GRAIN_DETAIL,
                "period": datetime(2026, 9, 1).date(),
                "channel": "Розница",
                "analytic_group_code": "00001",
                "analytic_group_name": "Бриллианты",
                "source_code": "ФактПлан",
                "contract_type_d": False,
                "use_flag": True,
                "qty_pcs": Decimal("1.000"),
                "mass_g": Decimal("2.500"),
                "request_ref": empty,
                "request_name": "",
                "plan_ref": empty,
                "plan_name": "",
                "cw_ref": empty,
                "cw_name": "",
                "nomenclature_ref": empty,
                "plan_type_name": "",
            }
            for offset in range(rows)
        ],
    )
    await session.commit()
    return batch.capture_id


async def _remaining(session, capture_id: int) -> int:
    return int(
        await session.scalar(
            select(func.count()).select_from(CaptureRow).where(CaptureRow.capture_id == capture_id)
        )
        or 0
    )


@pytest.mark.parametrize("first_row_no", [0, 1, 7, -3])
async def test_completeness_does_not_depend_on_where_numbering_starts(
    session, first_row_no
) -> None:
    """Полнота не опирается на «нумерация начинается с 1». Замечание ревью перед MR.

    Приёмный путь нумерует строки с единицы, но в СХЕМЕ этого не закреплено ничем. Прежняя
    реализация брала нижнюю границу нулём, поэтому при `row_no <= 0` цикл не выполнялся ни разу:
    возвращался ноль удалённых, версия помечалась очищенной, а строки оставались в регистре
    навсегда — скрытые от чтения, при выставленном `rows_purged_at`. То есть молча нарушался
    инвариант «признак выставлен ⇒ строк нет».
    """
    capture_id = await _seed_version(session, 5, first_row_no=first_row_no)
    assert await _remaining(session, capture_id) == 5

    deleted = await delete_rows_in_chunks(session, capture_id, chunk_rows=2)

    assert deleted == 5
    assert await _remaining(session, capture_id) == 0


async def test_empty_version_needs_no_statements(session) -> None:
    """У версии без строк удалять нечего — и это не отказ."""
    capture_id = await _seed_version(session, 1)
    await delete_rows_in_chunks(session, capture_id, chunk_rows=10)

    assert await delete_rows_in_chunks(session, capture_id, chunk_rows=10) == 0


async def test_single_row_with_huge_chunk_size(session) -> None:
    """Порция больше объёма — один запрос, и он завершает удаление."""
    capture_id = await _seed_version(session, 1)

    assert await delete_rows_in_chunks(session, capture_id, chunk_rows=10**9) == 1
    assert await _remaining(session, capture_id) == 0

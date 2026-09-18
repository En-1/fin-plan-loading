"""Нагрузочная проверка чанкованного удаления (F8.2, SC-009). Маркер `slow`.

⚠️ **Что этот файл НЕ доказывает.** Встраиваемая БД не воспроизводит ни эскалацию блокировок
MS SQL, ни рост журнала транзакций — то есть ровно то, ради чего порционное удаление и
выбрано. Зелёный прогон здесь **не является** проверенной стратегией удаления; он
подтверждает два других, тоже необходимых свойства:

  1. **полнота** — после удаления не остаётся ни одной строки версии, при объёме,
     сопоставимом с недельным захватом;
  2. **порционность** — удаление действительно идёт порциями заданного размера, а не одной
     командой. Проверяется счётчиком фактически выполненных `DELETE`: без него реализация
     могла бы «оптимизироваться» до одного запроса, тесты остались бы зелёными, а на боевой
     БД мы получили бы эскалацию блокировок на 150 тыс. строк.

Поведение целевой СУБД подтверждается замером на развёрнутом контуре (quickstart.md §2).

Объём в 150 тыс. строк на встраиваемой БД занимает десятки секунд на вставку, поэтому
основной прогон идёт на 60 тыс. — этого достаточно, чтобы порций было больше десятка, а
границы диапазонов не сходились с границами данных. Полный недельный объём проверяется
отдельным тестом, ещё более медленным.
"""
from __future__ import annotations

import time
from datetime import datetime
from decimal import Decimal

import pytest
from sqlalchemy import delete, event, func, insert, select

from app.capture.models import GRAIN_DETAIL, STATUS_ACCEPTED
from app.capture.purge import delete_rows_in_chunks
from db.models import CaptureBatch, CaptureRow

pytestmark = pytest.mark.slow

WEEKLY_ROWS = 150_000
DEFAULT_ROWS = 60_000
INSERT_BATCH = 5_000


async def _seed_big_version(session, rows: int) -> int:
    """Версия недельной гранулярности с `rows` строками. Значения детерминированы."""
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
    capture_id = batch.capture_id

    empty = bytes(16)
    base_period = datetime(2026, 9, 1).date()
    for start in range(1, rows + 1, INSERT_BATCH):
        chunk = [
            {
                "capture_id": capture_id,
                "row_no": row_no,
                "grain": GRAIN_DETAIL,
                "period": base_period,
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
            for row_no in range(start, min(start + INSERT_BATCH, rows + 1))
        ]
        await session.execute(insert(CaptureRow), chunk)
    await session.commit()
    return capture_id


def _count_delete_statements(session) -> list[int]:
    """Счётчик выполненных `DELETE` по `capture_row`. Возвращает мутируемый список-счётчик."""
    counter: list[int] = [0]

    @event.listens_for(session.sync_session, "do_orm_execute")
    def _observe(orm_execute_state):  # noqa: ANN001
        if orm_execute_state.is_delete:
            counter[0] += 1

    return counter


async def _remaining(session, capture_id: int) -> int:
    return int(
        await session.scalar(
            select(func.count()).select_from(CaptureRow).where(CaptureRow.capture_id == capture_id)
        )
        or 0
    )


@pytest.fixture
async def session(planning_sessionmaker):
    async with planning_sessionmaker() as db_session:
        yield db_session


async def test_chunked_delete_removes_everything_in_expected_portions(session) -> None:
    """Полнота и порционность на объёме, где порций больше десятка."""
    capture_id = await _seed_big_version(session, DEFAULT_ROWS)
    assert await _remaining(session, capture_id) == DEFAULT_ROWS
    chunk_rows = 5_000
    counter = _count_delete_statements(session)

    started = time.perf_counter()
    deleted = await delete_rows_in_chunks(session, capture_id, chunk_rows=chunk_rows)
    elapsed = time.perf_counter() - started

    assert deleted == DEFAULT_ROWS
    assert await _remaining(session, capture_id) == 0, "ни одной остаточной строки"
    # Порций ровно ceil(bound / chunk_rows): граница вычислена ДО цикла, поэтому число
    # запросов детерминировано и не зависит от того, как данные распределены.
    assert counter[0] == -(-DEFAULT_ROWS // chunk_rows) == 12
    print(f"\nчанкованное удаление {DEFAULT_ROWS} строк: {elapsed:.1f} с, порций {counter[0]}")


async def test_chunk_size_determines_the_number_of_statements(session) -> None:
    """Размер порции — параметр, и он действительно управляет числом запросов.

    Проверка нужна затем, что параметр существует ради боевой СУБД: если он ни на что не
    влияет, настраивать нечего, а вся аргументация про эскалацию блокировок повисает.
    """
    capture_id = await _seed_big_version(session, 20_000)
    counter = _count_delete_statements(session)

    deleted = await delete_rows_in_chunks(session, capture_id, chunk_rows=2_000)

    assert deleted == 20_000
    assert counter[0] == 10
    assert await _remaining(session, capture_id) == 0


async def test_gaps_in_row_numbers_do_not_break_completeness(session) -> None:
    """Корректность не опирается на непрерывность `row_no`.

    Приёмка F8.1 подтвердила, что `row_no` идёт 1..N без разрывов, но полагаться на это
    нельзя: удаление ведётся диапазоном, и при разрывах порция просто окажется меньше
    заявленной. Число запросов при этом остаётся `ceil(max(row_no) / chunk)` — оно
    определяется границей, а не данными.
    """
    capture_id = await _seed_big_version(session, 10_000)
    # Выбиваем половину строк: остаются только чётные номера.
    await session.execute(
        delete(CaptureRow).where(
            CaptureRow.capture_id == capture_id, CaptureRow.row_no % 2 == 1
        )
    )
    await session.commit()
    assert await _remaining(session, capture_id) == 5_000
    counter = _count_delete_statements(session)

    deleted = await delete_rows_in_chunks(session, capture_id, chunk_rows=1_000)

    assert deleted == 5_000, "удалено столько, сколько лежало, а не сколько объявлено"
    assert await _remaining(session, capture_id) == 0
    assert counter[0] == 10, "число порций задаёт граница, а не плотность данных"


async def test_weekly_volume_is_deleted_completely(session) -> None:
    """Недельный объём приёмки F8.1 — 150 тыс. строк (SC-009).

    Это объём, ЗАМЕРЕННЫЙ на приёмке F8.1, а не текущая боевая оценка: редакция 3 ТЗ
    поднимает недельную выборку до 200–400 тыс. строк, то есть в бою порций будет 40–80, а
    не 30. Механизм от этого не меняется (число порций растёт линейно), но цифру ниже не
    следует читать как боевую.

    Самый медленный тест набора: вставка 150 тыс. строк на встраиваемой БД дороже удаления.
    Смысл — показать, что на реальном объёме не возникает ни переполнения, ни деградации
    числа запросов, а не измерить время: измерение на этой СУБД непереносимо.
    """
    capture_id = await _seed_big_version(session, WEEKLY_ROWS)
    chunk_rows = 5_000
    counter = _count_delete_statements(session)

    started = time.perf_counter()
    deleted = await delete_rows_in_chunks(session, capture_id, chunk_rows=chunk_rows)
    elapsed = time.perf_counter() - started

    assert deleted == WEEKLY_ROWS
    assert await _remaining(session, capture_id) == 0
    assert counter[0] == WEEKLY_ROWS // chunk_rows == 30
    # Метаданные версии на месте: исчезают строки, а не свидетельство загрузки.
    batch = await session.get(CaptureBatch, capture_id)
    await session.refresh(batch)
    assert batch.row_count == WEEKLY_ROWS
    assert batch.checksum_qty_pcs == Decimal(WEEKLY_ROWS)
    print(f"\nчанкованное удаление {WEEKLY_ROWS} строк: {elapsed:.1f} с, порций {counter[0]}")

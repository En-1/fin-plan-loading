"""Путь записи публикации захвата: переключатель, движок, журнал, гонка, неблокированность (039).

Публикация идёт через синхронное `pyodbc`-соединение в рабочем потоке; переключатель
`CAPTURE_LOAD_WRITER` выбирает механизм вставки строк (`fast_executemany` — один
`executemany` на порцию с размерами параметров; `insertmanyvalues` — прежние страницы
INSERT). HTTP-контракт, данные и регистр — прежние, и это доказывает сравнительный тест
двух положений на одном и том же наборе.

Что здесь ДОКАЗЫВАЕТСЯ, а что нет: БД — in-memory SQLite, у неё нет ни `fast_executemany`,
ни `setinputsizes` (R-7). Доказывается маршрутизация движка (лениво, без соединения),
отказ старта на ином значении, эквивалентность данных двух положений, строка журнала и
неблокированность цикла событий. Слой `pyodbc` — доказательством на бою.
"""
from __future__ import annotations

import asyncio
import logging
import time
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any

import pydantic
import pytest
from sqlalchemy import event, func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

import app.routers.capture as capture_router
from app.capture import writer
from app.capture.insert_sizes import capture_input_sizes_listener
from app.capture.models import (
    GRAIN_DETAIL,
    GRAIN_SALES,
    GRAIN_SUMMARY,
    STATUS_ACCEPTED,
    parse_capture_meta,
)
from app.config import Settings, get_settings, reset_settings_cache
from db.models import Base, CaptureBatch, CaptureRow
from db.session import _coerce_sync_url, get_capture_engine, reset_engine
from tests.conftest import _asgi_client, _make_sqlite_engine
from tests.fixtures_capture import DEFAULT_AS_OF, make_capture, upload_files
from tests.fixtures_planning import seed_dictionaries

LOAD_URL = "/api/v1/fin-plan/capture/load"
WRITER_LOGGER = "fin_plan.capture.writer"
WRITERS = ("fast_executemany", "insertmanyvalues")

#: Движок ленивый: соединение не открывается, поэтому креды в URL не нужны — и их в
#: репозитории нет (П3). Параметр `driver=` проверяется драйвером только при connect.
MSSQL_URL = "mssql+pyodbc://db-host/app_fin_plan_db?driver=ODBC+Driver+18+for+SQL+Server"

#: Поля, которые не участвуют в сравнении двух свежих БД: автоинкремент и время СУБД.
VOLATILE_FIELDS = {"capture_id", "loaded_at"}


# --- T003: переключатель и движок -------------------------------------------------------


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        ("mssql+pyodbc://h/db?driver=X", "mssql+pyodbc://h/db?driver=X"),
        ("mssql+aioodbc://h/db?driver=X", "mssql+pyodbc://h/db?driver=X"),
        ("mssql://h/db", "mssql+pyodbc://h/db"),
        (
            "sqlite+aiosqlite:///file:x?mode=memory&cache=shared&uri=true",
            "sqlite:///file:x?mode=memory&cache=shared&uri=true",
        ),
        ("sqlite:///tmp/x.db", "sqlite:///tmp/x.db"),
    ],
)
def test_sync_url_is_the_inverse_of_async_coercion(given: str, expected: str) -> None:
    """Один DATABASE_URL на оба движка: sync-сторона приводит его к pyodbc/sqlite."""
    assert _coerce_sync_url(given) == expected


@pytest.mark.parametrize(("writer", "fast"), [(WRITERS[0], True), (WRITERS[1], False)])
async def test_switch_routes_engine(monkeypatch, writer: str, fast: bool) -> None:
    """REQ-6: положение переключателя — это флаг диалекта и слушатель размеров, не код вставки."""
    monkeypatch.setenv("DATABASE_URL", MSSQL_URL)
    monkeypatch.setenv("CAPTURE_LOAD_WRITER", writer)
    reset_settings_cache()
    reset_engine()
    try:
        engine = get_capture_engine()

        assert get_capture_engine() is engine  # кэш на процесс
        assert engine.dialect.driver == "pyodbc"
        assert engine.dialect.fast_executemany is fast
        assert engine.dialect.use_insertmanyvalues_wo_returning is (not fast)
        assert engine.pool.size() == 1
        assert engine.pool._max_overflow == 1  # noqa: SLF001 — публичного геттера нет
        # Движок ленивый: соединение не открывалось (хост фиктивный, connect упал бы).
        assert engine.pool.checkedin() == 0
        assert engine.pool.checkedout() == 0
        # Слушатель размеров — только на fast_executemany.
        assert event.contains(engine, "before_cursor_execute", capture_input_sizes_listener) is fast
    finally:
        reset_engine()
        reset_settings_cache()


def test_invalid_writer_refuses_startup(monkeypatch) -> None:
    """FR-004: иное значение — отказ старта с именем поля в тексте, а не тихий откат."""
    with pytest.raises(pydantic.ValidationError) as excinfo:
        Settings(database_url="sqlite://", capture_load_writer="bogus")
    assert "capture_load_writer" in str(excinfo.value)

    monkeypatch.setenv("DATABASE_URL", "sqlite://")
    monkeypatch.setenv("CAPTURE_LOAD_WRITER", "bogus")
    reset_settings_cache()
    with pytest.raises(pydantic.ValidationError) as excinfo:
        get_settings()
    assert "capture_load_writer" in str(excinfo.value)


# --- T008: US1 — данные прежние, журнал с путём, гонка, поток ---------------------------


@asynccontextmanager
async def _fresh_registry(monkeypatch, writer: str):
    """Свежая БД (схема + справочники) и клиент при заданном положении переключателя."""
    monkeypatch.setenv("CAPTURE_LOAD_WRITER", writer)
    reset_settings_cache()
    reset_engine()
    engine = _make_sqlite_engine()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    sessionmaker = async_sessionmaker(engine, expire_on_commit=False)
    async with sessionmaker() as session:
        await seed_dictionaries(session)
    try:
        async with _asgi_client(sessionmaker) as client:
            yield sessionmaker, client
    finally:
        await engine.dispose()
        reset_settings_cache()


async def _registry_snapshot(sessionmaker) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Заголовок версии (без автоинкремента и времени СУБД) и строки по `row_no`."""
    async with sessionmaker() as session:
        batch = (await session.execute(select(CaptureBatch))).scalars().one()
        rows = (
            (await session.execute(select(CaptureRow).order_by(CaptureRow.row_no))).scalars().all()
        )
    header = {
        c.key: getattr(batch, c.key)
        for c in CaptureBatch.__table__.columns
        if c.key not in VOLATILE_FIELDS
    }
    rows_out = [
        {c.key: getattr(row, c.key) for c in CaptureRow.__table__.columns if c.key != "capture_id"}
        for row in rows
    ]
    return header, rows_out


async def _publish_in_fresh_registry(monkeypatch, writer: str, headers: dict[str, str]) -> dict:
    async with _fresh_registry(monkeypatch, writer) as (sessionmaker, client):
        meta_json, rows_gz, _ = make_capture(12, GRAIN_SALES)
        response = await client.post(LOAD_URL, headers=headers, files=upload_files(meta_json, rows_gz))
        assert response.status_code == 201, response.text
        header, rows = await _registry_snapshot(sessionmaker)
    body = response.json()
    return {
        "header": header,
        "rows": rows,
        "body": {k: v for k, v in body.items() if k not in VOLATILE_FIELDS},
    }


async def test_same_file_both_paths_same_data(monkeypatch, auth_headers) -> None:
    """REQ-2/FR-007: один набор в двух свежих БД — одинаковые строки, заголовок и тело 201."""
    fast = await _publish_in_fresh_registry(monkeypatch, "fast_executemany", auth_headers)
    plain = await _publish_in_fresh_registry(monkeypatch, "insertmanyvalues", auth_headers)

    assert len(fast["rows"]) == 12
    assert fast["rows"] == plain["rows"]
    assert fast["header"] == plain["header"]
    assert fast["body"] == plain["body"]
    assert fast["body"]["created"] is True
    assert fast["body"]["grain"] == GRAIN_SALES


@pytest.mark.parametrize("writer", WRITERS)
async def test_publication_log_names_path_and_duration(
    planning_client, auth_headers, caplog, monkeypatch, writer: str
) -> None:
    """REQ-7/FR-010: одна INFO-строка публикации называет путь, зерно, строки и длительность."""
    monkeypatch.setenv("CAPTURE_LOAD_WRITER", writer)
    reset_settings_cache()
    meta_json, rows_gz, _ = make_capture(7, GRAIN_DETAIL)

    with caplog.at_level(logging.INFO, logger=WRITER_LOGGER):
        response = await planning_client.post(
            LOAD_URL, headers=auth_headers, files=upload_files(meta_json, rows_gz)
        )

    assert response.status_code == 201
    published = [
        record.getMessage()
        for record in caplog.records
        if record.name == WRITER_LOGGER and "Опубликована версия захвата" in record.getMessage()
    ]
    assert len(published) == 1
    message = published[0]
    assert f"as_of={DEFAULT_AS_OF}" in message
    assert f"grain={GRAIN_DETAIL}" in message
    assert "строк=7" in message
    assert "неизвестных групп=0" in message
    assert f"путь={writer}" in message
    assert "длительность=" in message and message.endswith(" с")
    seconds = float(message.rsplit("длительность=", 1)[1].removesuffix(" с"))
    assert seconds >= 0.0


async def test_race_resolves_to_winner(
    planning_client, planning_sessionmaker, auth_headers, monkeypatch
) -> None:
    """REQ-4/FR-006: победитель приземлился между нашим чтением и вставкой — UNIQUE решает."""
    meta_json, rows_gz, _ = make_capture(5, GRAIN_SUMMARY)
    meta = parse_capture_meta(meta_json)
    # Победитель уже в регистре — но наш читатель «не видит» его до отката.
    async with planning_sessionmaker() as session:
        winner = CaptureBatch(
            as_of=meta.as_of,
            grain=meta.grain,
            fingerprint=meta.fingerprint,
            row_count=meta.row_count,
            checksum_qty_pcs=meta.checksum_qty_pcs,
            checksum_mass_g=meta.checksum_mass_g,
            checksum_mass_fine_g=meta.checksum_mass_fine_g,
            checksum_cost_rub=meta.checksum_cost_rub,
            status=STATUS_ACCEPTED,
            loaded_at=datetime(2026, 8, 14, 9, 1, 0),
            loaded_by="rival-job@karatov.co",
        )
        session.add(winner)
        await session.flush()
        winner_id = winner.capture_id
        await session.commit()

    real_find = writer.find_capture_version
    reads: list[datetime] = []

    def _blind_on_first_read(session, as_of, grain):
        reads.append(as_of)
        if len(reads) == 1:
            return None
        return real_find(session, as_of, grain)

    monkeypatch.setattr(writer, "find_capture_version", _blind_on_first_read)

    response = await planning_client.post(
        LOAD_URL, headers=auth_headers, files=upload_files(meta_json, rows_gz)
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["created"] is False
    assert body["capture_id"] == winner_id
    assert len(reads) == 2  # до вставки (вслепую) и после отката (настоящее чтение)
    async with planning_sessionmaker() as session:
        assert await session.scalar(select(func.count()).select_from(CaptureBatch)) == 1
        assert await session.scalar(select(func.count()).select_from(CaptureRow)) == 0


async def test_loop_is_not_blocked(planning_client, auth_headers, monkeypatch) -> None:
    """Публикация идёт в рабочем потоке: пока она спит, цикл событий тикает."""
    real_publish = capture_router.publish_capture

    def _slow_publish(*args: Any, **kwargs: Any) -> Any:
        time.sleep(0.2)
        return real_publish(*args, **kwargs)

    monkeypatch.setattr("app.routers.capture.publish_capture", _slow_publish)
    ticks = 0

    async def _tick() -> None:
        nonlocal ticks
        for _ in range(20):
            await asyncio.sleep(0.01)
            ticks += 1

    meta_json, rows_gz, _ = make_capture(3)
    response, _ = await asyncio.gather(
        planning_client.post(LOAD_URL, headers=auth_headers, files=upload_files(meta_json, rows_gz)),
        _tick(),
    )

    assert response.status_code == 201, response.text
    assert ticks >= 10

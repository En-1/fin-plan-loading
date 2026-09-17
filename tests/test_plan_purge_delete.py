"""Реальное удаление версии планового регистра (F10, US2) — постусловия и отказы.

Проверяется то, что нельзя проверить на сухом прогоне: строк версии не осталось, метаданные целы
во всём, кроме отметки очистки, строки ОСТАЛЬНЫХ версий не тронуты, а «текущий план» изменился
ровно на то, что предсказал сухой прогон. Последнее — главное: расхождение «предпросмотр показал
одно, удалило другое» и есть тот дефект, из-за которого необратимая операция становится
неуправляемой.

Честная оговорка: SQLite воспроизводит ПОСТУСЛОВИЯ (сколько строк осталось, что вернулось к
предыдущей версии, целы ли метаданные), но НЕ механику MS SQL — порционность под блокировками и
поведение журнала транзакций проверяются на приёмке
(`specs/013-udalenie-versii-plana/quickstart.md`).
"""
from __future__ import annotations

from decimal import Decimal

from sqlalchemy import func, select

from app.planning.queries import current_plan_statement
from db.models import LoadBatch, PlanBatchPurge, PlanOutputFact
from tests.fixtures_planning import (
    operational_fixture_cells,
    operational_fixture_subset_cells,
    workbook_bytes,
)

LOAD_URL = "/api/v1/fin-plan/plan-output/load"
BATCHES_URL = "/api/v1/fin-plan/plan-output/batches"
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _upload(cells: dict[str, object], filename: str = "purge.xlsx") -> dict:
    return {"file": (filename, workbook_bytes(cells), XLSX_MIME)}


async def _load(client, auth_headers, cells: dict[str, object], *, year: int = 2026) -> int:
    r = await client.post(
        LOAD_URL,
        files=_upload(cells),
        data={"year": str(year), "plan_kind": "Оперативный"},
        headers=auth_headers,
    )
    assert r.status_code == 201, r.text
    return r.json()["load_batch_id"]


def _purge_url(batch_id: int) -> str:
    return f"{BATCHES_URL}/{batch_id}"


async def _rows_by_batch(sessionmaker) -> dict[int, int]:
    """Снимок «сколько строк у каждой версии» — эталон для сверки до/после."""
    async with sessionmaker() as session:
        rows = (
            await session.execute(
                select(PlanOutputFact.load_batch_id, func.count())
                .group_by(PlanOutputFact.load_batch_id)
            )
        ).all()
    return dict(rows)


async def _current_plan(sessionmaker) -> dict[tuple, Decimal | None]:
    """«Текущий план» правилом чтения потребителя: кортеж измерений → значение массы."""
    current = current_plan_statement().subquery()
    async with sessionmaker() as session:
        rows = (
            await session.execute(
                select(
                    current.c.period,
                    current.c.indicator_code,
                    current.c.plan_kind_code,
                    current.c.direction_code,
                    current.c.analytic_group_code,
                    current.c.contract_type_code,
                    current.c.mass_g,
                )
            )
        ).all()
    return {tuple(r[:6]): r[6] for r in rows}


async def _batch_snapshot(sessionmaker, batch_id: int) -> tuple:
    async with sessionmaker() as session:
        row = (
            await session.execute(
                select(
                    LoadBatch.loaded_at,
                    LoadBatch.loaded_by,
                    LoadBatch.source_file,
                    LoadBatch.param_year,
                    LoadBatch.param_plan_kind,
                    LoadBatch.as_of,
                    LoadBatch.row_count,
                    LoadBatch.status,
                    LoadBatch.capture_id,
                    LoadBatch.mapping_version,
                ).where(LoadBatch.id == batch_id)
            )
        ).one()
    return tuple(row)


# ---------------------------------------------------------------------------
# Постусловия удаления
# ---------------------------------------------------------------------------


async def test_rows_disappear_and_metadata_survives(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Строк нет, запись версии цела во всём, кроме появившейся отметки очистки (FR-008…FR-011)."""
    other = await _load(planning_client, auth_headers, operational_fixture_cells(2026), year=2026)
    victim = await _load(planning_client, auth_headers, operational_fixture_cells(2027), year=2027)
    before = await _batch_snapshot(planning_sessionmaker, victim)
    rows_before = await _rows_by_batch(planning_sessionmaker)

    r = await planning_client.delete(
        _purge_url(victim), params={"confirm": "true"}, headers=auth_headers
    )
    assert r.status_code == 200, r.text
    body = r.json()

    assert body["mode"] == "real"
    assert body["rows_deleted"] == 3
    assert body["resumed"] is False
    assert body["batch"]["rows_purged_at"] is not None
    # `row_count` — объявленное при загрузке число, НЕ счётчик текущих строк.
    assert body["batch"]["row_count"] == 3

    async with planning_sessionmaker() as session:
        left = await session.scalar(
            select(func.count())
            .select_from(PlanOutputFact)
            .where(PlanOutputFact.load_batch_id == victim)
        )
        marker = await session.scalar(select(LoadBatch.rows_purged_at).where(LoadBatch.id == victim))
    assert left == 0
    assert marker is not None
    # Все прочие поля версии — те же. Сверяется СНИМОК целиком, а не поле за полем: правка,
    # затронувшая одно неожидаемое поле, иначе прошла бы незамеченной.
    assert await _batch_snapshot(planning_sessionmaker, victim) == before

    # Строки чужой версии не тронуты.
    rows_after = await _rows_by_batch(planning_sessionmaker)
    assert rows_after == {other: rows_before[other]}


async def test_shadowed_rows_vanish_without_touching_the_current_plan(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Аналог версии 8: план меняется ровно на НЕперекрытые кортежи, а не на все строки версии.

    Это контрольная цифра приёмки в миниатюре: на бою удаление версии-проверки шаблона обязано
    убрать из оперативного плана 5 строк из 15, а не 15.
    """
    victim = await _load(planning_client, auth_headers, operational_fixture_cells())
    overlay = await _load(planning_client, auth_headers, operational_fixture_subset_cells())
    plan_before = await _current_plan(planning_sessionmaker)

    dry = await planning_client.delete(_purge_url(victim), headers=auth_headers)
    assert dry.status_code == 200, dry.text
    predicted = dry.json()["impact"]

    real = await planning_client.delete(
        _purge_url(victim), params={"confirm": "true"}, headers=auth_headers
    )
    assert real.status_code == 200, real.text
    plan_after = await _current_plan(planning_sessionmaker)

    # Предсказание сухого прогона и факт совпали — иначе предпросмотр бесполезен.
    assert len(plan_before) - len(plan_after) == predicted["tuples_disappearing"] == 1
    # Кортежи, перекрытые более новой версией, не изменились ни по составу, ни по значению.
    overlaid = {key: value for key, value in plan_before.items() if key in plan_after}
    assert {key: plan_after[key] for key in overlaid} == overlaid
    async with planning_sessionmaker() as session:
        overlay_rows = await session.scalar(
            select(func.count())
            .select_from(PlanOutputFact)
            .where(PlanOutputFact.load_batch_id == overlay)
        )
    assert overlay_rows == 2


async def test_deleting_a_newer_version_reverts_tuples_to_the_older_one(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Кортежи, которые есть в более СТАРОЙ версии, показывают её значения — без действий извне.

    Это и есть причина, по которой Р1 выбрал удаление строк, а не флаг деактивации: запрос
    потребителя не меняется, кортежи возвращаются к предыдущей версии сами.
    """
    older = await _load(planning_client, auth_headers, operational_fixture_subset_cells())
    victim = await _load(planning_client, auth_headers, operational_fixture_cells())

    dry = (await planning_client.delete(_purge_url(victim), headers=auth_headers)).json()
    assert dry["impact"]["tuples_reverting"] == 2

    r = await planning_client.delete(
        _purge_url(victim), params={"confirm": "true"}, headers=auth_headers
    )
    assert r.status_code == 200, r.text

    plan = await _current_plan(planning_sessionmaker)
    # Значения «Бриллиантов» — из старой версии (111/222), а не из удалённой (100/200).
    masses = sorted(value for value in plan.values() if value is not None)
    assert masses == [Decimal("111.00"), Decimal("222.00")]
    async with planning_sessionmaker() as session:
        older_rows = await session.scalar(
            select(func.count())
            .select_from(PlanOutputFact)
            .where(PlanOutputFact.load_batch_id == older)
        )
    assert older_rows == 2


async def test_version_without_rows_still_gets_marker_and_audit(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Р5: метаданные не удаляются даже при нулевом числе строк, и «нечего удалять» — тоже факт."""
    batch = await _load(planning_client, auth_headers, operational_fixture_cells())
    async with planning_sessionmaker() as session:
        await session.execute(
            PlanOutputFact.__table__.delete().where(PlanOutputFact.load_batch_id == batch)
        )
        await session.commit()

    r = await planning_client.delete(
        _purge_url(batch), params={"confirm": "true"}, headers=auth_headers
    )
    assert r.status_code == 200, r.text
    assert r.json()["rows_deleted"] == 0
    assert r.json()["impact"]["rows_total"] == 0

    async with planning_sessionmaker() as session:
        marker = await session.scalar(select(LoadBatch.rows_purged_at).where(LoadBatch.id == batch))
        runs = await session.scalar(select(func.count()).select_from(PlanBatchPurge))
    assert marker is not None
    assert runs == 1


# ---------------------------------------------------------------------------
# Безопасное состояние по умолчанию (FR-002)
# ---------------------------------------------------------------------------


async def test_missing_confirm_is_a_dry_run_and_changes_nothing(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Забытый параметр обязан давать предпросмотр, а не удаление."""
    batch = await _load(planning_client, auth_headers, operational_fixture_cells())

    r = await planning_client.delete(_purge_url(batch), headers=auth_headers)

    assert r.status_code == 200, r.text
    assert r.json()["mode"] == "dry"
    assert r.json()["rows_deleted"] == 0
    assert r.json()["batch"]["rows_purged_at"] is None
    assert await _rows_by_batch(planning_sessionmaker) == {batch: 3}


async def test_non_affirmative_confirm_values_never_delete(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Второй способ «забыть параметр»: передать его не тем значением.

    Проверяется не КАКОЙ будет исход (сухой прогон или отказ формы), а что он НЕ «real»: у
    необратимой операции любой неоднозначный вход обязан быть безопасным. Литеральные `"1"`/
    `"yes"` FastAPI приводит к истине для `bool`, поэтому здесь их нет — они означают именно
    подтверждение; проверяются значения, которые подтверждением НЕ являются.
    """
    batch = await _load(planning_client, auth_headers, operational_fixture_cells())

    for value in ("false", "0", "no", "off", "", "maybe"):
        r = await planning_client.delete(
            _purge_url(batch), params={"confirm": value}, headers=auth_headers
        )
        assert r.status_code in (200, 422), (value, r.text)
        if r.status_code == 200:
            assert r.json()["mode"] == "dry", value
        # И главное — данные на месте после каждой попытки.
        assert await _rows_by_batch(planning_sessionmaker) == {batch: 3}


# ---------------------------------------------------------------------------
# Отказы: ни один не пишет в аудит
# ---------------------------------------------------------------------------


async def test_unknown_version_is_404_without_audit_record(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    await _load(planning_client, auth_headers, operational_fixture_cells())

    r = await planning_client.delete(
        _purge_url(999_999), params={"confirm": "true"}, headers=auth_headers
    )

    assert r.status_code == 404
    async with planning_sessionmaker() as session:
        runs = await session.scalar(select(func.count()).select_from(PlanBatchPurge))
    assert runs == 0, "прогона не было — списывать нечего"


async def test_repeated_deletion_is_409_in_both_modes_without_second_audit_record(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Второе списание того, чего уже нет, было бы ложью в журнале (FR-024)."""
    batch = await _load(planning_client, auth_headers, operational_fixture_cells())
    first = await planning_client.delete(
        _purge_url(batch), params={"confirm": "true"}, headers=auth_headers
    )
    assert first.status_code == 200, first.text

    again = await planning_client.delete(
        _purge_url(batch), params={"confirm": "true"}, headers=auth_headers
    )
    dry_again = await planning_client.delete(_purge_url(batch), headers=auth_headers)

    assert again.status_code == 409
    assert dry_again.status_code == 409, "предпросмотр без предмета — тоже отказ"
    async with planning_sessionmaker() as session:
        runs = await session.scalar(select(func.count()).select_from(PlanBatchPurge))
    assert runs == 1, "после отказов новых записей в журнале быть не должно"


async def test_zero_chunk_rows_is_422_and_deletes_nothing(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    batch = await _load(planning_client, auth_headers, operational_fixture_cells())

    r = await planning_client.delete(
        _purge_url(batch), params={"confirm": "true", "chunk_rows": "0"}, headers=auth_headers
    )

    assert r.status_code == 422
    assert await _rows_by_batch(planning_sessionmaker) == {batch: 3}


async def test_author_comes_from_the_token_not_from_the_request(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Принцип III (аудируемость): автора прогона клиент задать не может."""
    batch = await _load(planning_client, auth_headers, operational_fixture_cells())

    r = await planning_client.delete(
        _purge_url(batch),
        params={"confirm": "true", "requested_by": "someone-else@example.com"},
        headers=auth_headers,
    )

    assert r.status_code == 200, r.text
    assert r.json()["requested_by"] == "user@karatov.co"
    async with planning_sessionmaker() as session:
        stored = await session.scalar(select(PlanBatchPurge.requested_by))
    assert stored == "user@karatov.co"


# ---------------------------------------------------------------------------
# Защита по умолчанию (принцип VI)
# ---------------------------------------------------------------------------


async def test_purge_endpoint_is_closed_without_a_token(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Путь УДАЛЕНИЯ обязан быть закрыт, и это проверяется по HTTP, а не только по исходнику.

    Структурную проверку «гард навешен на роутер» держит `tests/test_router_guards.py` — она
    сильнее (не зависит от внимательности автора следующего хендлера), но не показывает, что
    именно этот путь ведёт себя как ожидается. Здесь — второй, независимый угол.
    """
    batch = await _load(planning_client, auth_headers, operational_fixture_cells())

    r = await planning_client.delete(_purge_url(batch), params={"confirm": "true"})

    assert r.status_code == 401
    assert await _rows_by_batch(planning_sessionmaker) == {batch: 3}


async def test_token_of_another_service_cannot_delete(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Токен без `fin_plan` в claim `services` — 403, и ни одна строка не исчезает."""
    from tests.conftest import make_token

    batch = await _load(planning_client, auth_headers, operational_fixture_cells())
    foreign = {"Authorization": f"Bearer {make_token(services=['other_service'])}"}

    r = await planning_client.delete(
        _purge_url(batch), params={"confirm": "true"}, headers=foreign
    )

    assert r.status_code == 403
    assert await _rows_by_batch(planning_sessionmaker) == {batch: 3}


async def test_chunk_rows_above_the_configured_maximum_is_422(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Порцию можно уменьшить, но не увеличить: настройка задаёт МАКСИМУМ (S3 ревью).

    Без верхней границы клиент передаёт `chunk_rows=1000000` и получает удаление одной
    транзакцией — то есть снимает ровно ту защиту, ради которой порционность существует (порог
    эскалации блокировок MS SQL ~5000 на объект, раздувание журнала общей платформенной БД).
    """
    batch = await _load(planning_client, auth_headers, operational_fixture_cells())

    too_big = await planning_client.delete(
        _purge_url(batch),
        params={"confirm": "true", "chunk_rows": "1000000"},
        headers=auth_headers,
    )
    smaller = await planning_client.delete(
        _purge_url(batch), params={"chunk_rows": "1"}, headers=auth_headers
    )

    assert too_big.status_code == 422
    assert smaller.status_code == 200, "меньшую порцию брать можно — она только безопаснее"
    assert await _rows_by_batch(planning_sessionmaker) == {batch: 3}

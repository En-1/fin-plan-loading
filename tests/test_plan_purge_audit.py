"""Журнал удалений планового регистра (F10, FR-013…FR-015).

Принцип III требует, чтобы факт удаления аудировался. Здесь проверяется, что журнал отвечает на
четыре разных вопроса, а не на один:

  - «кто смотрел предпросмотр и не стал» — запись режима `dry`;
  - «кто удалил и что при этом изменилось у потребителя» — запись `real` с пятью числами;
  - «был ли прогон, которому нечего удалять» — тоже запись, потому что «нечего было удалять» это
    факт, а не отсутствие события;
  - «прервался ли прогон на середине» — незакрытый `finished_at` плюс отметка на версии, которая
    появилась ДО первой порции.

Последний пункт — самый важный и единственный, который нельзя проверить снаружи: он про ПОРЯДОК
транзакций. Свидетельство обязано существовать раньше разрушения, иначе смерть процесса оставила
бы разрушенную версию без записи о том, что в ней было.
"""
from __future__ import annotations

import pytest
from sqlalchemy import func, select

from app.planning.purge import (
    PlanPurgeAlreadyRunningError,
    execute_purge,
    plan_version_purge,
)
from db.models import LoadBatch, PlanBatchPurge, PlanOutputFact, db_now
from tests.fixtures_planning import (
    operational_fixture_cells,
    operational_fixture_subset_cells,
    workbook_bytes,
)

LOAD_URL = "/api/v1/fin-plan/plan-output/load"
BATCHES_URL = "/api/v1/fin-plan/plan-output/batches"
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


async def _load(client, auth_headers, cells=None, *, year: int = 2026) -> int:
    r = await client.post(
        LOAD_URL,
        files={
            "file": (
                "purge.xlsx",
                workbook_bytes(cells if cells is not None else operational_fixture_cells(year)),
                XLSX_MIME,
            )
        },
        data={"year": str(year), "plan_kind": "Оперативный"},
        headers=auth_headers,
    )
    assert r.status_code == 201, r.text
    return r.json()["load_batch_id"]


def _purge_url(batch_id: int) -> str:
    return f"{BATCHES_URL}/{batch_id}"


async def _runs(sessionmaker) -> list[dict]:
    async with sessionmaker() as session:
        rows = (
            await session.execute(
                select(
                    PlanBatchPurge.purge_id,
                    PlanBatchPurge.load_batch_id,
                    PlanBatchPurge.mode,
                    PlanBatchPurge.requested_by,
                    PlanBatchPurge.started_at,
                    PlanBatchPurge.finished_at,
                    PlanBatchPurge.chunk_rows,
                    PlanBatchPurge.rows_total,
                    PlanBatchPurge.rows_in_current_plan,
                    PlanBatchPurge.tuples_reverting,
                    PlanBatchPurge.tuples_disappearing,
                    PlanBatchPurge.rows_deleted,
                    PlanBatchPurge.resumed,
                ).order_by(PlanBatchPurge.purge_id)
            )
        ).all()
    return [dict(row._mapping) for row in rows]


async def test_dry_run_is_recorded_with_the_same_five_numbers(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """«Смотрели предпросмотр и не стали» — доказуемый факт, а не отсутствие следа.

    Числа последствия пишутся В ЖУРНАЛ, а не только в ответ: через полгода их не пересчитать —
    регистр другой. Именно по ним человек принимал решение, и запись обязана это сохранить.
    """
    victim = await _load(planning_client, auth_headers)
    await _load(planning_client, auth_headers, operational_fixture_subset_cells())

    r = await planning_client.delete(_purge_url(victim), headers=auth_headers)
    assert r.status_code == 200, r.text

    runs = await _runs(planning_sessionmaker)
    assert len(runs) == 1
    run = runs[0]
    assert run["mode"] == "dry"
    assert run["load_batch_id"] == victim
    assert run["rows_deleted"] == 0
    assert run["resumed"] is False
    assert run["finished_at"] is not None, "сухому прогону нечего прерывать — он закрыт"
    assert (
        run["rows_total"],
        run["rows_in_current_plan"],
        run["tuples_reverting"],
        run["tuples_disappearing"],
    ) == (3, 1, 0, 1)
    # И то же самое в ответе — журнал и ответ не должны расходиться.
    impact = r.json()["impact"]
    assert (impact["rows_total"], impact["rows_in_current_plan"]) == (3, 1)

    # Сухой прогон отметку не выставил.
    async with planning_sessionmaker() as session:
        marker = await session.scalar(select(LoadBatch.rows_purged_at).where(LoadBatch.id == victim))
    assert marker is None


async def test_real_run_records_actual_rows_and_applied_chunk(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """`chunk_rows` хранится ЗНАЧЕНИЕМ: через полгода настройка может быть другой."""
    victim = await _load(planning_client, auth_headers)

    r = await planning_client.delete(
        _purge_url(victim),
        params={"confirm": "true", "chunk_rows": "2"},
        headers=auth_headers,
    )
    assert r.status_code == 200, r.text

    runs = await _runs(planning_sessionmaker)
    assert len(runs) == 1
    assert runs[0]["mode"] == "real"
    assert runs[0]["chunk_rows"] == 2
    assert runs[0]["rows_deleted"] == 3
    assert runs[0]["finished_at"] is not None
    assert runs[0]["started_at"] <= runs[0]["finished_at"]


async def test_dry_then_real_leaves_two_records(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Журнал фиксирует ПРОГОНЫ, а не изменения: предпросмотр и удаление — два события."""
    victim = await _load(planning_client, auth_headers)

    await planning_client.delete(_purge_url(victim), headers=auth_headers)
    await planning_client.delete(
        _purge_url(victim), params={"confirm": "true"}, headers=auth_headers
    )

    runs = await _runs(planning_sessionmaker)
    assert [run["mode"] for run in runs] == ["dry", "real"]
    assert [run["rows_deleted"] for run in runs] == [0, 3]


async def test_nothing_to_delete_is_still_a_record(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """«Нечего было удалять» — тоже факт, и принцип III требует его аудировать."""
    batch = await _load(planning_client, auth_headers)
    async with planning_sessionmaker() as session:
        await session.execute(
            PlanOutputFact.__table__.delete().where(PlanOutputFact.load_batch_id == batch)
        )
        await session.commit()

    r = await planning_client.delete(
        _purge_url(batch), params={"confirm": "true"}, headers=auth_headers
    )
    assert r.status_code == 200, r.text

    runs = await _runs(planning_sessionmaker)
    assert len(runs) == 1
    assert (runs[0]["rows_total"], runs[0]["rows_deleted"]) == (0, 0)


# ---------------------------------------------------------------------------
# Порядок транзакций: свидетельство раньше разрушения
# ---------------------------------------------------------------------------


class _DieOnNthCommit:
    """Уронить транзакцию на N-м `commit()` — прерывание НАСТОЯЩЕГО порционного удаления.

    Почему так, а не подменой `delete_rows_in_chunks` на «удали одну строку и упади»: подделка
    обязана была бы сама дописать фактическое число в журнал, и тест проверял бы свойство
    ПОДДЕЛКИ, а не кода. Здесь исполняется настоящая функция, и падает она между порциями — то
    есть ровно там, где падает процесс на бою.

    Счёт ведётся с момента установки обёртки: `commit` № 1 — первая транзакция прогона (отметка
    очистки + запись журнала), дальше по одному на каждую порцию.
    """
    def __init__(self, session, fail_on: int) -> None:
        self.session = session
        self.fail_on = fail_on
        self.calls = 0
        self._original = session.commit

    def __enter__(self):  # noqa: ANN204
        self.session.commit = self._commit
        return self

    def __exit__(self, *exc) -> None:
        self.session.commit = self._original

    async def _commit(self) -> None:
        self.calls += 1
        if self.calls == self.fail_on:
            raise RuntimeError("процесс умер между порциями")
        await self._original()


async def test_marker_and_audit_exist_before_the_first_chunk(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """FR-013. Прогон падает между порциями — и это состояние ОПОЗНАВАЕМО.

    Проверяется порядок транзакций настоящего кода: версия из 3 строк удаляется порциями по 1,
    падение — на третьем `commit`, то есть после первой порции. После падения обязаны
    наблюдаться три вещи: отметка на версии (значит, чтение сервисом уже не отдаёт строк), запись
    журнала с НЕзакрытым `finished_at` (значит, прогон опознаётся как прерванный) и остаток строк
    (значит, есть что дочищать). Обратный порядок транзакций оставил бы разрушенную версию без
    свидетельства о том, что в ней было.
    """
    victim = await _load(planning_client, auth_headers)

    async with planning_sessionmaker() as session:
        target = await plan_version_purge(session, victim, chunk_rows=1)
        with _DieOnNthCommit(session, fail_on=3), pytest.raises(RuntimeError):
            await execute_purge(session, target, confirm=True, requested_by="op@example.com")

    async with planning_sessionmaker() as session:
        marker = await session.scalar(
            select(LoadBatch.rows_purged_at).where(LoadBatch.id == victim)
        )
        left = await session.scalar(
            select(func.count())
            .select_from(PlanOutputFact)
            .where(PlanOutputFact.load_batch_id == victim)
        )
    runs = await _runs(planning_sessionmaker)

    assert marker is not None, "отметка обязана появиться ДО первой порции"
    assert left > 0, "часть строк обязана остаться — иначе тест не про прерывание"
    assert len(runs) == 1
    assert runs[0]["finished_at"] is None, "незакрытый прогон — признак прерывания"
    assert runs[0]["rows_total"] == 3, "в журнале записано, что было в версии до разрушения"


async def test_interrupted_run_records_how_many_rows_it_managed(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """FR-014. Прерванный прогон показывает, сколько УСПЕЛ, — не `NULL` и не `rows_total`.

    Единственный тест, который РАЗЛИЧАЕТ «по факту» и «по плану»: во всех остальных прогонах
    `rows_deleted == rows_total`, поэтому подмена фактического счётчика плановым числом их не
    уронила бы (найдено гейтом `/speckit-verify`, В-2). Здесь падение приходится на четвёртый
    `commit`: две порции по одной строке успели, третья нет, и журнал обязан сказать `2`.

    Отсюда требование к реализации: число дописывается ПОСЛЕ КАЖДОЙ порции, в той же транзакции,
    что и сама порция. Заполняй его только финализация — здесь стоял бы `NULL`, то есть
    «неизвестно» вместо «успели столько».
    """
    victim = await _load(planning_client, auth_headers)

    async with planning_sessionmaker() as session:
        target = await plan_version_purge(session, victim, chunk_rows=1)
        with _DieOnNthCommit(session, fail_on=4), pytest.raises(RuntimeError):
            await execute_purge(session, target, confirm=True, requested_by="op@example.com")

    runs = await _runs(planning_sessionmaker)
    async with planning_sessionmaker() as session:
        left = await session.scalar(
            select(func.count())
            .select_from(PlanOutputFact)
            .where(PlanOutputFact.load_batch_id == victim)
        )

    assert left == 1, "две порции по одной строке успели, третья — нет"
    assert runs[0]["rows_deleted"] == 2, "журнал показывает ФАКТ, а не план"
    assert runs[0]["rows_total"] == 3
    assert runs[0]["finished_at"] is None


async def test_resuming_an_interrupted_run_gets_its_own_record(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Дочистка — отдельный прогон с признаком `resumed`, а не «вторая попытка» прежней записи.

    И отметка при дочистке НЕ перезаписывается: она отвечает на вопрос «с какого момента
    потребитель видел неполную версию», а этот момент — первый, не последний.
    """
    victim = await _load(planning_client, auth_headers)

    async with planning_sessionmaker() as session:
        target = await plan_version_purge(session, victim, chunk_rows=1)
        with _DieOnNthCommit(session, fail_on=3), pytest.raises(RuntimeError):
            await execute_purge(session, target, confirm=True, requested_by="op@example.com")
    async with planning_sessionmaker() as session:
        marker_after_crash = await session.scalar(
            select(LoadBatch.rows_purged_at).where(LoadBatch.id == victim)
        )

    # Без `resume=true` дочистка НЕ выполняется: снаружи «прогон прерван» неотличимо от «прогон
    # идёт», и трактовать вызов как дочистку по умолчанию значило бы позволить второму прогону
    # делить строки с первым (второй проход ревью).
    without_resume = await planning_client.delete(
        _purge_url(victim), params={"confirm": "true"}, headers=auth_headers
    )
    assert without_resume.status_code == 409, without_resume.text

    r = await planning_client.delete(
        _purge_url(victim),
        params={"confirm": "true", "resume": "true"},
        headers=auth_headers,
    )

    assert r.status_code == 200, r.text
    assert r.json()["resumed"] is True, "дочистка обязана быть видна в отчёте"
    runs = await _runs(planning_sessionmaker)
    assert len(runs) == 2, "отказ без `resume` записи не создал — прогона не было"
    assert [run["resumed"] for run in runs] == [False, True]
    assert runs[1]["finished_at"] is not None

    async with planning_sessionmaker() as session:
        left = await session.scalar(
            select(func.count())
            .select_from(PlanOutputFact)
            .where(PlanOutputFact.load_batch_id == victim)
        )
        marker_now = await session.scalar(
            select(LoadBatch.rows_purged_at).where(LoadBatch.id == victim)
        )
    assert left == 0
    assert marker_now == marker_after_crash, "момент начала очистки перезаписывать нельзя"


async def test_refusals_add_no_records(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """404 и 409 — не прогоны. Журнал фиксирует прогоны, а этих не было (FR-023/FR-024)."""
    victim = await _load(planning_client, auth_headers)
    await planning_client.delete(
        _purge_url(victim), params={"confirm": "true"}, headers=auth_headers
    )
    before = len(await _runs(planning_sessionmaker))

    assert (
        await planning_client.delete(_purge_url(999_999), headers=auth_headers)
    ).status_code == 404
    assert (
        await planning_client.delete(
            _purge_url(victim), params={"confirm": "true"}, headers=auth_headers
        )
    ).status_code == 409

    assert len(await _runs(planning_sessionmaker)) == before


async def test_second_concurrent_run_is_refused_not_split(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Два прогона по одной версии не делят строки между собой (S5 ревью).

    Воспроизводится состояние «первый прогон уже выставил отметку», после чего второй вызов
    приходит с ПОДГОТОВКОЙ, сделанной до этого (отметка в снимке пуста) — то есть ровно так, как
    выглядела бы гонка. Ожидание: отказ `409`, а не второй прогон, делящий строки с первым.

    Почему это важно не для данных, а для журнала: лишних строк гонка не удаляет, но оставляет две
    записи, сумма `rows_deleted` которых равна `rows_total`, и ни одна не отражает факта целиком —
    журнал перестаёт быть однозначным свидетельством, а именно эту роль ему отвёл принцип III.
    """
    victim = await _load(planning_client, auth_headers)

    async with planning_sessionmaker() as session:
        target = await plan_version_purge(session, victim, chunk_rows=5000)
        # Отметку выставляет «кто-то другой» — конкурирующий прогон, уже начавшийся.
        await session.execute(
            LoadBatch.__table__.update().where(LoadBatch.id == victim).values(rows_purged_at=db_now())
        )
        await session.commit()

        with pytest.raises(PlanPurgeAlreadyRunningError):
            await execute_purge(session, target, confirm=True, requested_by="op@example.com")

    runs = await _runs(planning_sessionmaker)
    assert runs == [], "отказавший прогон не пишется в журнал: он не состоялся"
    async with planning_sessionmaker() as session:
        left = await session.scalar(
            select(func.count())
            .select_from(PlanOutputFact)
            .where(PlanOutputFact.load_batch_id == victim)
        )
    assert left == 3, "ни одна строка не удалена вторым прогоном"


async def test_call_during_a_running_purge_is_refused_without_resume(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Вызов по версии с выставленной отметкой требует явного `resume` (второй проход ревью).

    Отметка стоит, строки остались — снаружи это состояние неотличимо от «прогон идёт прямо
    сейчас»: незакрытый `finished_at` есть у обоих. Сервис различить их не может, поэтому дочистка
    не может быть исходом ПО УМОЛЧАНИЮ: иначе вызов во время идущего прогона молча стал бы вторым
    прогоном, делящим строки с первым, и в журнале осталось бы два половинчатых свидетельства.

    `resume` — тот же приём, что `confirm`: утвердительная форма там, где ошибка молчалива.
    """
    victim = await _load(planning_client, auth_headers)
    async with planning_sessionmaker() as session:
        await session.execute(
            LoadBatch.__table__.update()
            .where(LoadBatch.id == victim)
            .values(rows_purged_at=db_now())
        )
        await session.commit()

    refused = await planning_client.delete(
        _purge_url(victim), params={"confirm": "true"}, headers=auth_headers
    )
    dry_refused = await planning_client.delete(_purge_url(victim), headers=auth_headers)

    assert refused.status_code == 409, refused.text
    assert "resume=true" in refused.json()["detail"]
    assert dry_refused.status_code == 409, "предпросмотр по такой версии тоже отказывает"
    assert await _runs(planning_sessionmaker) == [], "отказы в журнал не пишутся"
    async with planning_sessionmaker() as session:
        left = await session.scalar(
            select(func.count())
            .select_from(PlanOutputFact)
            .where(PlanOutputFact.load_batch_id == victim)
        )
    assert left == 3, "ни одна строка не удалена"

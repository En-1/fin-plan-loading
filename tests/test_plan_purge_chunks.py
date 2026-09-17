"""Порционность удаления строк планового регистра (F10, Р4/FR-012).

Проверяется свойство КОДА, а не свойство данных: число `DELETE`-запросов определяется размером
порции и размахом идентификаторов, посчитанным один раз до цикла, — не наблюдением «строк больше
нет». Разница существенна: во втором случае число итераций зависело бы от состояния данных, и
удаление под конкурентной записью могло бы не завершиться.

Второй сюжет файла — **строки чужих версий**. Это главное отличие от F8.2, и на нём легко
ошибиться при копировании: у захвата ключ порции `capture_row.row_no` нумеруется ВНУТРИ версии, а
здесь `plan_output_fact.id` глобален для всей таблицы. Забытое условие `load_batch_id = :victim`
превратило бы `id <= upper` в «удалить всё, что загружено раньше», и тест на НЕперемешанных
идентификаторах этого бы не заметил — версии лежат подряд, и границы диапазона случайно совпали бы
с границами версии.

Честная оговорка: SQLite воспроизводит ЧИСЛО и ФОРМУ запросов, но не механику MS SQL —
эскалацию блокировок и поведение журнала транзакций. Они проверяются на приёмке
(`specs/013-udalenie-versii-plana/quickstart.md`, п. 5).
"""
from __future__ import annotations

import math
from datetime import date

from sqlalchemy import event, func, insert, select

from app.planning.purge import delete_rows_in_chunks
from db.models import PlanOutputFact
from tests.fixtures_planning import operational_fixture_cells, workbook_bytes

LOAD_URL = "/api/v1/fin-plan/plan-output/load"
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


async def _load(client, auth_headers, *, year: int = 2026) -> int:
    r = await client.post(
        LOAD_URL,
        files={
            "file": ("purge.xlsx", workbook_bytes(operational_fixture_cells(year)), XLSX_MIME)
        },
        data={"year": str(year), "plan_kind": "Оперативный"},
        headers=auth_headers,
    )
    assert r.status_code == 201, r.text
    return r.json()["load_batch_id"]


class _DeleteCounter:
    """Считает `DELETE`-запросы по `plan_output_fact`, а не все запросы вообще.

    Счётчик на всех запросах ловил бы и `SELECT` границ, и служебные — тест доказывал бы
    «сколько-то запросов было», что не утверждение.
    """

    def __init__(self, sessionmaker) -> None:
        self.engine = sessionmaker.kw["bind"].sync_engine
        self.count = 0

    def __enter__(self) -> _DeleteCounter:
        event.listen(self.engine, "after_cursor_execute", self._on_execute)
        return self

    def __exit__(self, *exc) -> None:
        event.remove(self.engine, "after_cursor_execute", self._on_execute)

    def _on_execute(self, _conn, _cursor, statement, *_args) -> None:  # noqa: ANN001
        normalized = " ".join(statement.split()).upper()
        if normalized.startswith("DELETE FROM PLAN_OUTPUT_FACT"):
            self.count += 1


async def _id_span(sessionmaker, batch_id: int) -> tuple[int, int]:
    async with sessionmaker() as session:
        return (
            await session.execute(
                select(func.min(PlanOutputFact.id), func.max(PlanOutputFact.id)).where(
                    PlanOutputFact.load_batch_id == batch_id
                )
            )
        ).one()


async def test_chunk_larger_than_the_version_is_a_single_statement(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Порционность не должна стоить лишних запросов там, где данных мало."""
    batch = await _load(planning_client, auth_headers)

    with _DeleteCounter(planning_sessionmaker) as counter:
        async with planning_sessionmaker() as session:
            deleted = await delete_rows_in_chunks(session, batch, chunk_rows=5000)

    assert deleted == 3
    assert counter.count == 1


async def test_statement_count_follows_the_chunk_size_not_the_data(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Число запросов = ceil(размах id / порция) — предсказуемо ДО прогона.

    Именно это и означает «зависит от кода, а не от состояния данных»: ожидание считается
    формулой из границ, прочитанных отдельно, а не подгоняется под факт.
    """
    batch = await _load(planning_client, auth_headers)
    low, high = await _id_span(planning_sessionmaker, batch)
    chunk = 1
    expected = math.ceil((high - low + 1) / chunk)

    with _DeleteCounter(planning_sessionmaker) as counter:
        async with planning_sessionmaker() as session:
            deleted = await delete_rows_in_chunks(session, batch, chunk_rows=chunk)

    assert deleted == 3
    assert counter.count == expected


async def test_chunked_delete_never_touches_other_versions(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Строки чужих версий с идентификаторами ВНУТРИ диапазона удаляемой — целы.

    Идентификаторы здесь перемешаны намеренно и прямым `INSERT`: штатная загрузка пишет версию
    одной пакетной вставкой, поэтому её `id` идут подряд, и диапазон удаляемой версии не
    накрывает чужих строк — то есть тест на «нормальных» данных не проверил бы условие
    `load_batch_id = :victim` вовсе. На боевой БД перемешанные идентификаторы даёт параллельная
    загрузка, и цена ошибки там — чужие версии целиком.
    """
    victim = await _load(planning_client, auth_headers, year=2026)
    neighbour = await _load(planning_client, auth_headers, year=2027)
    low, high = await _id_span(planning_sessionmaker, victim)

    # Строка чужой версии с `id` ВНУТРИ диапазона удаляемой: занимаем `low + 1`, освободив его
    # удалением своей строки. Без условия `load_batch_id` порция снесла бы её вместе с остальными
    # строками диапазона — именно это и проверяет ассерция `neighbour_left == 4`.
    async with planning_sessionmaker() as session:
        interleaved_id = low + 1
        await session.execute(
            PlanOutputFact.__table__.delete().where(PlanOutputFact.id == interleaved_id)
        )
        await session.execute(
            insert(PlanOutputFact).values(
                id=interleaved_id,
                period=date(2027, 7, 1),
                indicator_code="План выпуска",
                plan_kind_code="Оперативный",
                direction_code="Итого",
                analytic_group_code="00005",  # «Цепи» — группа, которой нет в фикстуре загрузки
                contract_type_code="С покупателем",
                mass_g=777,
                load_batch_id=neighbour,
            )
        )
        await session.commit()

    async with planning_sessionmaker() as session:
        await delete_rows_in_chunks(session, victim, chunk_rows=1)

    async with planning_sessionmaker() as session:
        victim_left = await session.scalar(
            select(func.count())
            .select_from(PlanOutputFact)
            .where(PlanOutputFact.load_batch_id == victim)
        )
        neighbour_left = await session.scalar(
            select(func.count())
            .select_from(PlanOutputFact)
            .where(PlanOutputFact.load_batch_id == neighbour)
        )
        interleaved_alive = await session.scalar(
            select(func.count())
            .select_from(PlanOutputFact)
            .where(PlanOutputFact.id == interleaved_id)
        )
    assert victim_left == 0
    assert neighbour_left == 4, "чужая версия обязана сохранить все свои строки"
    assert interleaved_alive == 1, "строка внутри диапазона, но чужой версии — не трогается"
    assert low <= interleaved_id <= high


async def test_deleting_an_empty_version_makes_no_statements(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Пустая версия: границ нет, цикл не выполняется ни разу — и это не отказ.

    Проверка защищает от соблазна начинать цикл с нуля: `min(id)` читается ИЗ ДАННЫХ, и на
    пустой версии `max(id)` равен `NULL`, что и есть условие выхода.
    """
    batch = await _load(planning_client, auth_headers)
    async with planning_sessionmaker() as session:
        await session.execute(
            PlanOutputFact.__table__.delete().where(PlanOutputFact.load_batch_id == batch)
        )
        await session.commit()

    with _DeleteCounter(planning_sessionmaker) as counter:
        async with planning_sessionmaker() as session:
            deleted = await delete_rows_in_chunks(session, batch, chunk_rows=5000)

    assert deleted == 0
    assert counter.count == 0


async def test_gaps_in_identifiers_do_not_break_completeness(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Дыры в диапазоне `id` — порции меньше заявленной, но НИ ОДНОЙ строки не остаётся.

    Корректность не опирается ни на непрерывность `id`, ни на его начало: обе границы берутся из
    данных. Дыру создаём удалением строки из середины версии.
    """
    batch = await _load(planning_client, auth_headers)
    low, high = await _id_span(planning_sessionmaker, batch)
    async with planning_sessionmaker() as session:
        await session.execute(
            PlanOutputFact.__table__.delete().where(PlanOutputFact.id == low + 1)
        )
        await session.commit()

    async with planning_sessionmaker() as session:
        deleted = await delete_rows_in_chunks(session, batch, chunk_rows=1)

    async with planning_sessionmaker() as session:
        left = await session.scalar(
            select(func.count())
            .select_from(PlanOutputFact)
            .where(PlanOutputFact.load_batch_id == batch)
        )
    assert deleted == 2
    assert left == 0
    assert high > low

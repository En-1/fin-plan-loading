"""Последствие удаления версии планового регистра (F10, US1) — расчёт, который ничего не меняет.

FR-005/FR-006/FR-007. Проверяется ЗОЛОТОЙ НАБОР пяти чисел целиком, а не каждое по отдельности:
роль golden-master для этой фичи исполняет именно он (plan.md → Constitution Check, принцип III,
последняя строка). Набор из пяти чисел, сошедшийся по частям, но не сошедшийся целиком, — ровно
тот дефект, который не падает: оператор увидит «420 строк, все в плане» и не заметит, что 420
кортежей исчезнут совсем, а не вернутся к предыдущей версии.

Три случая, и они не иллюстрации, а формы боевых данных (замер 2026-08-24):

  - `LONE` — версия за отдельный год: 420 строк, все в текущем плане, все кортежи исчезнут
    совсем (аналог версии 9 — файл 2026 года, загруженный с `year=2027`);
  - `SHADOWED` — версия, часть кортежей которой перекрыта БОЛЕЕ НОВОЙ версией: 15 строк, в плане
    5, исчезнут 5, а 10 удалятся НЕЗАМЕТНО (аналог версии 8 — проверка шаблона, перекрытая
    версией 14). Именно этот случай отличает «убираю мусор» от «меняю действующий план»;
  - `REVERTING` — версия, кортежи которой встречаются также в БОЛЕЕ СТАРОЙ версии: удаление
    вернёт значения к ней. На боевом контуре такого случая сейчас нет, и без синтетической
    фикстуры `tuples_reverting` не был бы проверен ничем.

Версии создаются ШТАТНЫМ путём записи (HTTP-загрузка), а не прямыми `INSERT`: расчёт обязан
работать на данных той формы, которую создаёт сервис, а не на удобной для теста. Идентификаторы
нигде не зашиты — берутся из ответов загрузки.
"""
from __future__ import annotations

import re

import pytest
from sqlalchemy import Select, func, select

from app.planning import purge
from app.planning.purge import (
    DeletionImpact,
    PlanBatchAlreadyPurgedError,
    PlanBatchNotFoundError,
    PlanPurgeAlreadyRunningError,
    measure_impact,
    plan_version_purge,
)
from app.planning.queries import current_plan_statement
from db.models import LoadBatch, PlanOutputFact, db_now
from tests.fixtures_planning import (
    operational_fixture_cells,
    operational_fixture_subset_cells,
    workbook_bytes,
)

LOAD_URL = "/api/v1/fin-plan/plan-output/load"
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


def _as_tuple(impact: DeletionImpact) -> tuple[int, int, int, int, int]:
    """Золотой набор: пять чисел в порядке контракта эндпоинта."""
    return (
        impact.rows_total,
        impact.rows_in_current_plan,
        impact.tuples_reverting,
        impact.tuples_disappearing,
        impact.rows_shadowed,
    )


async def _sessionless_impact(sessionmaker, batch_id: int) -> DeletionImpact:
    async with sessionmaker() as session:
        return await measure_impact(session, batch_id)


# ---------------------------------------------------------------------------
# Золотой набор на трёх формах боевых данных
# ---------------------------------------------------------------------------


async def test_lone_version_all_tuples_disappear(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Аналог версии 9: кортежей этой версии нет больше нигде — исчезнут ВСЕ.

    Отдельный год делает кортежи уникальными по `period`, как это и произошло на бою: версия за
    2027-й (F11.1: период — явная дата в ячейке, поэтому фикстура и параметр `year` согласованы)
    не пересекается ни с одной другой версией.
    """
    await _load(planning_client, auth_headers, operational_fixture_cells(2026), year=2026)
    lone = await _load(planning_client, auth_headers, operational_fixture_cells(2027), year=2027)

    impact = await _sessionless_impact(planning_sessionmaker, lone)

    # 3 строки: Бриллианты×Июль, Бриллианты×Август, Массовка×Июль (C4 пусто — строки нет).
    assert _as_tuple(impact) == (3, 3, 0, 3, 0)


async def test_partially_shadowed_version_distinguishes_invisible_rows(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Аналог версии 8: 2 кортежа из 3 перекрыты более НОВОЙ версией.

    Ключевая проверка фичи. Удаление такой версии меняет план только на НЕперекрытые кортежи —
    на бою это 5 строк из 15, и именно поэтому текущий оперативный план обязан стать 24 строками,
    а не 14. Набор, в котором `rows_shadowed` посчитан неверно, сделал бы «удалю мусор» и «изменю
    действующий план» неотличимыми.
    """
    shadowed = await _load(planning_client, auth_headers, operational_fixture_cells())
    # Более новая версия с ПОДМНОЖЕСТВОМ кортежей: перекрывает 2 из 3.
    await _load(planning_client, auth_headers, operational_fixture_subset_cells())

    impact = await _sessionless_impact(planning_sessionmaker, shadowed)

    assert _as_tuple(impact) == (3, 1, 0, 1, 2)


async def test_version_over_an_older_one_reverts_tuples(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Зеркальный случай: под удаляемой версией лежит БОЛЕЕ СТАРАЯ с теми же кортежами.

    После удаления значения по этим кортежам не исчезнут, а вернутся к старой версии — план
    «поедет, но останется». Это единственный случай, в котором `tuples_reverting` не ноль, и
    на боевом контуре его сейчас нет.
    """
    await _load(planning_client, auth_headers, operational_fixture_subset_cells())
    reverting = await _load(planning_client, auth_headers, operational_fixture_cells())

    impact = await _sessionless_impact(planning_sessionmaker, reverting)

    # Все 3 строки в плане (версия самая новая); 2 кортежа вернутся к старой версии, 1 исчезнет.
    assert _as_tuple(impact) == (3, 3, 2, 1, 0)


async def test_version_without_rows_measures_all_zeroes(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Версия без строк — штатный вход расчёта, а не особый случай.

    `SUM(CASE …)` над пустой выборкой даёт `NULL`, и без `COALESCE` «в плане ничего нет»
    превратилось бы в `None` — то есть в 500 при сериализации ответа.
    """
    batch = await _load(planning_client, auth_headers, operational_fixture_cells())
    async with planning_sessionmaker() as session:
        await session.execute(
            PlanOutputFact.__table__.delete().where(PlanOutputFact.load_batch_id == batch)
        )
        await session.commit()

    impact = await _sessionless_impact(planning_sessionmaker, batch)

    assert _as_tuple(impact) == (0, 0, 0, 0, 0)


# ---------------------------------------------------------------------------
# Инварианты и запрет второй реализации правила чтения
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("year", [2026, 2027])
async def test_invariant_reverting_plus_disappearing_equals_in_current_plan(
    planning_client, planning_sessionmaker, auth_headers, year
) -> None:
    """FR-006. Нарушение инварианта означало бы, что «текущий план» посчитан НЕ ТЕМ правилом.

    Внутри одной версии кортеж измерений уникален (`uq_plan_output_fact_version`), поэтому строка
    и кортеж соответствуют один к одному. Разойдись эти числа — расчёт считал бы кортежи по
    другому составу измерений, чем правило чтения.
    """
    await _load(planning_client, auth_headers, operational_fixture_subset_cells())
    batch = await _load(planning_client, auth_headers, operational_fixture_cells(year), year=year)

    impact = await _sessionless_impact(planning_sessionmaker, batch)

    assert impact.tuples_reverting + impact.tuples_disappearing == impact.rows_in_current_plan
    assert impact.rows_shadowed == impact.rows_total - impact.rows_in_current_plan
    assert impact.rows_shadowed >= 0


async def _impact_computed_by_hand(sessionmaker, victim: int) -> tuple[int, int, int, int, int]:
    """Те же пять чисел, посчитанные В PYTHON по сырым строкам, БЕЗ `current_plan_statement()`.

    Это сознательная ВТОРАЯ реализация правила чтения — и она живёт в тесте, а не в коде: смысл
    проверки FR-007 в том, чтобы расчёт сошёлся с правилом, написанным независимо. Сверка через
    ту же самую функцию, на которой построен расчёт, не смогла бы обнаружить расхождение вовсе —
    она сравнивала бы функцию с собой (замечание гейта `/speckit-verify`, З-3).

    Правило воспроизводится дословно по контракту регистра: победитель кортежа 6 измерений — строка
    версии с наибольшим `(loaded_at, load_batch_id)`.
    """
    async with sessionmaker() as session:
        rows = (
            await session.execute(
                select(
                    PlanOutputFact.period,
                    PlanOutputFact.indicator_code,
                    PlanOutputFact.plan_kind_code,
                    PlanOutputFact.direction_code,
                    PlanOutputFact.analytic_group_code,
                    PlanOutputFact.contract_type_code,
                    PlanOutputFact.load_batch_id,
                    LoadBatch.loaded_at,
                ).join(LoadBatch, LoadBatch.id == PlanOutputFact.load_batch_id)
            )
        ).all()

    winners: dict[tuple, tuple] = {}
    versions_by_tuple: dict[tuple, set[int]] = {}
    victim_rows = 0
    for row in rows:
        key = tuple(row[:6])
        versions_by_tuple.setdefault(key, set()).add(row.load_batch_id)
        if row.load_batch_id == victim:
            victim_rows += 1
        rank = (row.loaded_at, row.load_batch_id)
        if key not in winners or rank > winners[key][0]:
            winners[key] = (rank, row.load_batch_id)

    in_plan = [key for key, (_rank, batch) in winners.items() if batch == victim]
    reverting = sum(1 for key in in_plan if versions_by_tuple[key] - {victim})
    disappearing = len(in_plan) - reverting
    return (victim_rows, len(in_plan), reverting, disappearing, victim_rows - len(in_plan))


@pytest.mark.parametrize("subset_first", [True, False])
async def test_impact_agrees_with_the_reading_rule_written_independently(
    planning_client, planning_sessionmaker, auth_headers, subset_first
) -> None:
    """FR-007: расчёт обязан сойтись с правилом чтения, реализованным НЕЗАВИСИМО.

    Оба порядка загрузки: подмножество раньше удаляемой версии (случай `reverting`) и позже
    (случай `shadowed`) — чтобы независимая реализация проверяла обе ветки, а не одну.

    Разойдись расчёт с правилом, оператор увидел бы предпросмотр, не совпадающий с тем, что
    реально изменится у потребителя, — и разошлись бы они МОЛЧА: оба запроса выполняются без
    ошибки.
    """
    if subset_first:
        await _load(planning_client, auth_headers, operational_fixture_subset_cells())
        victim = await _load(planning_client, auth_headers, operational_fixture_cells())
    else:
        victim = await _load(planning_client, auth_headers, operational_fixture_cells())
        await _load(planning_client, auth_headers, operational_fixture_subset_cells())

    impact = await _sessionless_impact(planning_sessionmaker, victim)
    by_hand = await _impact_computed_by_hand(planning_sessionmaker, victim)

    assert _as_tuple(impact) == by_hand
    # И заодно: инвариант FR-006 держится на НЕЗАВИСИМО посчитанных числах, а не только на
    # производном свойстве датакласса (замечание гейта, З-2).
    assert by_hand[2] + by_hand[3] == by_hand[1]


async def test_in_current_plan_agrees_with_the_published_reading_rule(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Дополнительный угол: то же число через саму опубликованную функцию.

    Слабее предыдущего теста (сравнивает расчёт с функцией, на которой он построен), но ловит
    другую ошибку — расхождение состава измерений между расчётом и `DIMENSION_COLUMNS`.
    """
    shadowed = await _load(planning_client, auth_headers, operational_fixture_cells())
    await _load(planning_client, auth_headers, operational_fixture_subset_cells())

    async with planning_sessionmaker() as session:
        impact = await measure_impact(session, shadowed)
        current = current_plan_statement().subquery()
        independently = await session.scalar(
            select(func.count()).select_from(current).where(current.c.load_batch_id == shadowed)
        )

    assert impact.rows_in_current_plan == independently


# ---------------------------------------------------------------------------
# Подготовка прогона: состояния версии и отказы
# ---------------------------------------------------------------------------


async def test_missing_version_is_rejected_before_anything_happens(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    await _load(planning_client, auth_headers, operational_fixture_cells())
    async with planning_sessionmaker() as session:
        with pytest.raises(PlanBatchNotFoundError):
            await plan_version_purge(session, 999_999, chunk_rows=5000)


async def test_already_purged_version_is_rejected_in_any_mode(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Отметка стоит И строк ноль — отказ. Второе списание того, чего нет, было бы ложью в журнале."""
    batch = await _load(planning_client, auth_headers, operational_fixture_cells())
    async with planning_sessionmaker() as session:
        await session.execute(
            PlanOutputFact.__table__.delete().where(PlanOutputFact.load_batch_id == batch)
        )
        await session.execute(
            LoadBatch.__table__.update()
            .where(LoadBatch.id == batch)
            .values(rows_purged_at=db_now())
        )
        await session.commit()

    async with planning_sessionmaker() as session:
        with pytest.raises(PlanBatchAlreadyPurgedError):
            await plan_version_purge(session, batch, chunk_rows=5000)


async def test_interrupted_run_is_resumable_not_rejected(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Отметка стоит, а строки ОСТАЛИСЬ — прерванный прогон: дочистка, а не отказ.

    По более простому критерию («отметка стоит → отказ») такая версия навсегда осталась бы с
    половиной строк, скрытых от чтения сервисом и видимых потребителю прямым SQL, и дочистить её
    через сервис было бы нельзя — а принцип II запрещает делать это руками в БД.
    """
    batch = await _load(planning_client, auth_headers, operational_fixture_cells())
    async with planning_sessionmaker() as session:
        await session.execute(
            LoadBatch.__table__.update()
            .where(LoadBatch.id == batch)
            .values(rows_purged_at=db_now())
        )
        await session.commit()

    async with planning_sessionmaker() as session:
        # Без `resume` подготовка отказывает: «прогон идёт» и «прогон прерван» снаружи неотличимы
        # (второй проход ревью). Флаг — утверждение человека, что прогон именно прерван.
        with pytest.raises(PlanPurgeAlreadyRunningError):
            await plan_version_purge(session, batch, chunk_rows=5000)
        target = await plan_version_purge(session, batch, chunk_rows=5000, resume=True)

    assert target.resumed is True
    assert target.impact.rows_total == 3


async def test_zero_chunk_is_rejected_by_the_module_itself(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Порция нулевого размера — не «удалить всё», а цикл, который не завершится."""
    batch = await _load(planning_client, auth_headers, operational_fixture_cells())
    async with planning_sessionmaker() as session:
        with pytest.raises(ValueError):
            await plan_version_purge(session, batch, chunk_rows=0)


async def test_measuring_impact_changes_nothing(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Расчёт — чистое чтение: ни строк, ни признаков, ни записей журнала он не создаёт."""
    batch = await _load(planning_client, auth_headers, operational_fixture_cells())

    async with planning_sessionmaker() as session:
        before = await session.scalar(select(func.count()).select_from(PlanOutputFact))
        await measure_impact(session, batch)
        await plan_version_purge(session, batch, chunk_rows=5000)
        after = await session.scalar(select(func.count()).select_from(PlanOutputFact))
        marker = await session.scalar(select(LoadBatch.rows_purged_at).where(LoadBatch.id == batch))

    assert before == after == 3
    assert marker is None


# ---------------------------------------------------------------------------
# Синтаксическая проверка под MS SQL: агрегат не должен стоять над подзапросом
#
# Авария F10 (2026-08-25): `SUM(CASE WHEN EXISTS (…) THEN 1 ELSE 0 END)` — на SQLite норма,
# на MS SQL `Cannot perform an aggregate function on an expression containing an aggregate or a
# subquery` (msg 130). Все 634 теста на SQLite были зелёными, а эндпоинт отдавал 500 на КАЖДОЙ
# существующей боевой версии. Класс ошибок принципиально невидим на SQLite — единственный способ
# поймать его до боя — скомпилировать реальный запрос под `mssql.dialect()` и разобрать SQL.
#
# Проверка ниже намеренно СИНТАКСИЧЕСКАЯ и хрупкая: она разбирает текст компилированного запроса
# скобочным сканером, а не полноценным SQL-парсером. Это осознанная цена (см. CLAUDE.md, «Грабли»,
# запись про `SUM(CASE WHEN EXISTS`): цена пропуска — 500 на каждом вызове удаления версии в бою.
# ---------------------------------------------------------------------------

#: Только те агрегатные функции, что реально встречаются в агрегатных запросах F10 — список НЕ
#: обобщается на произвольный SQL сервиса, чтобы не плодить ложные срабатывания на чужих запросах.
#: TODO(F10, узкий хотфикс): детектор ниже применяется к ОДНОМУ запросу
#: (`_in_plan_and_reverting_statement`), а не ко всем агрегатным запросам сервиса — регресс того
#: же класса в другом месте (`count_batch_rows`, границы `delete_rows_in_chunks`, будущие запросы)
#: этой проверкой замечен не будет. Сегодня они вручную сверены компиляцией под `mssql.dialect()`
#: (см. `git log` на этот коммит) и подзапросов не содержат. Расширение на все statement-builder'ы
#: сервиса — за рамками узкого хотфикса аварии, следующая задача, если понадобится.
_AGGREGATE_FUNCS = ("sum", "count")

#: Строковые литералы в компилированном SQL могут содержать несбалансированные скобки
#: (`'a)b'`) и подстроки-триггеры (`'select('`) — их нужно вырезать ДО сканирования скобок,
#: иначе сканер либо потеряет баланс молча, либо даст ложное срабатывание на данных, а не на коде.
#: `''` внутри литерала SQL — экранированный апостроф, не конец строки.
_STRING_LITERAL = re.compile(r"'(?:[^']|'')*'")


def _aggregate_argument_spans(sql: str) -> list[str]:
    """Извлечь текст аргументов каждого вызова агрегатной функции из компилированного SQL.

    Простой скобочный сканер, а не SQL-парсер: находит `имя(` на границе слова, затем считает
    глубину скобок до парной закрывающей. Для узкой задачи «агрегат не должен содержать подзапрос»
    этого достаточно и не требует зависимости от SQL-грамматики — но именно поэтому у сканера ЕСТЬ
    предохранители против собственных слепых зон (см. `_STRING_LITERAL` и проверку баланса ниже):
    молчаливый ложный проход опаснее падения теста, потому что он и есть повторение аварии.

    Границы слова (`\\b`) в маркере отсекают `checksum(`/`count_1(` от `sum(`/`count(` — без них
    сканер срабатывал бы на ЧУЖОЙ функции или на алиасе колонки, содержащем имя агрегата подстрокой.
    """
    sql = _STRING_LITERAL.sub("''", sql)
    spans: list[str] = []
    for name in _AGGREGATE_FUNCS:
        for match in re.finditer(rf"\b{name}\(", sql, flags=re.IGNORECASE):
            depth = 1
            pos = match.end()
            while depth > 0 and pos < len(sql):
                if sql[pos] == "(":
                    depth += 1
                elif sql[pos] == ")":
                    depth -= 1
                pos += 1
            # Скобки не сошлись — сканер вышел по границе строки, а не по закрывающей скобке.
            # Молчание здесь означало бы «агрегата нет», хотя на самом деле сканер просто сдался:
            # тест обязан упасть с понятной причиной, а не тихо потерять предмет проверки.
            assert depth == 0, (
                f"скобки после {name}( не сбалансированы — сканер неприменим к этому SQL"
            )
            spans.append(sql[match.end() : pos - 1])
    return spans


def _compile_for_mssql(stmt: Select) -> str:
    from sqlalchemy.dialects import mssql

    return str(stmt.compile(dialect=mssql.dialect()))


def test_no_aggregate_sits_directly_over_a_subquery_on_mssql() -> None:
    """Форма, реально исполняемая `measure_impact`, не содержит `SUM`/`COUNT` над `EXISTS`.

    Компилируется ИМЕННО объект, который строит боевой код
    (`purge._in_plan_and_reverting_statement`), а не пересобранный в тесте эквивалент: расхождение
    теста и кода — ровно то, что уже один раз случилось (SQLite принимал форму, которая ломала бой,
    и никакой прогон на SQLite не мог этого показать).
    """
    stmt = purge._in_plan_and_reverting_statement(1)

    compiled = _compile_for_mssql(stmt)
    spans = _aggregate_argument_spans(compiled)

    assert spans, "запрос не содержит ни одного агрегата — проверка потеряла предмет"
    offending = [s for s in spans if "exists" in s.lower() or "select" in s.lower()]
    assert not offending, (
        "агрегат стоит прямо над подзапросом — на MS SQL это msg 130 "
        f"(Cannot perform an aggregate function on an expression containing a subquery): {offending}"
    )
    # Сам EXISTS в запросе остаться ОБЯЗАН — просто не под агрегатом, а в определении производной
    # таблицы. Без этой ассерции проверка выше могла бы пройти и на запросе, где EXISTS пропал
    # вовсе, то есть проверяла бы не то же самое поведение.
    assert "exists" in compiled.lower()


def test_the_detector_catches_the_bug_it_was_written_for() -> None:
    """Самопроверка сканера: он ОБЯЗАН ловить агрегат над подзапросом — минимальный пример.

    Без этого теста синтаксическая проверка выше могла бы молча деградировать (например, если бы
    кто-то ослабил `_aggregate_argument_spans`) и превратиться в вечно зелёную проверку без
    предмета. Форма ниже — МИНИМАЛЬНАЯ, а не буквальное воспроизведение аварийного запроса: сути
    проверки («сканер видит подзапрос под агрегатом») внутренности `current_plan_statement()` и
    состав `DIMENSION_COLUMNS` не касаются, и завязка на них сделала бы тест хрупким по причине,
    не связанной с тем, что он проверяет (сменится состав измерений — упадёт тест про сканер).
    Реальная аварийная форма — в докстринге `_in_plan_and_reverting_statement`, здесь её пересказ
    не нужен.
    """
    from sqlalchemy import case

    buggy_statement = select(
        func.sum(case((select(PlanOutputFact.id).exists(), 1), else_=0))
    )

    compiled = _compile_for_mssql(buggy_statement)
    offending = [s for s in _aggregate_argument_spans(compiled) if "exists" in s.lower()]

    assert offending, "сканер обязан находить агрегат над EXISTS — иначе он ничего не проверяет"

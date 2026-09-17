"""Чтение очищенной версии не притворяется полным (F10, US3 — FR-016…FR-018).

Дефект, который эта фича могла бы создать, если бы остановилась на удалении: «версия есть, строк
ноль» становится неотличимо от «версия пустая». Ровно та ошибка, которую F8.2 уже разбирала, и
сформулированный там урок — **ошибаться в сторону «недоступно», а не «неполное как полное»**.

Три пути чтения ведут себя по-разному, и каждое различие — решение, а не случайность:

  - `/batches` очищенную версию ПОКАЗЫВАЕТ (с признаком): скрыть значило бы, что версия исчезла
    из журнала загрузок, — прямое противоречие требованию «метаданные сохраняются»;
  - `/batches/rows` строк не отдаёт, но и НЕ ОТКАЗЫВАЕТ: эндпоинт принимает список версий, и
    отказ ударил бы по версиям, к удалению не относящимся. Вместо отказа — явное перечисление;
  - `/batches/export` добавляет ЛИСТ, а не строку-примечание в основной лист: примечание сдвинуло
    бы индексы строк и сломало оффлайн-разбор, ради которого плоская выгрузка и существует.

Отдельная проверка — версия «в процессе очистки» (отметка стоит, строки ещё есть). Именно она
доказывает, что условие чтения стоит на ПРИЗНАКЕ, а не на «строк и так нет»: между первой и
последней порцией строки физически на месте, и отдать их значило бы показать неполное как полное.
"""
from __future__ import annotations

from io import BytesIO

from openpyxl import load_workbook
from sqlalchemy import func, select

from app.planning.export import PURGED_SHEET_TITLE
from db.models import LoadBatch, PlanOutputFact, db_now
from tests.fixtures_planning import operational_fixture_cells, workbook_bytes

LOAD_URL = "/api/v1/fin-plan/plan-output/load"
BATCHES_URL = "/api/v1/fin-plan/plan-output/batches"
ROWS_URL = "/api/v1/fin-plan/plan-output/batches/rows"
EXPORT_URL = "/api/v1/fin-plan/plan-output/batches/export"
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


async def _purge(client, auth_headers, batch_id: int) -> None:
    r = await client.delete(
        f"{BATCHES_URL}/{batch_id}", params={"confirm": "true"}, headers=auth_headers
    )
    assert r.status_code == 200, r.text


async def _mark_purging_without_deleting(sessionmaker, batch_id: int) -> None:
    """Состояние «очищается»: отметка выставлена, строки ещё на месте.

    На боевой БД это окно между первой и последней порцией; здесь оно воспроизводится прямой
    правкой признака, потому что проверяется поведение ЧТЕНИЯ, а не удаления.
    """
    async with sessionmaker() as session:
        await session.execute(
            LoadBatch.__table__.update()
            .where(LoadBatch.id == batch_id)
            .values(rows_purged_at=db_now())
        )
        await session.commit()


# ---------------------------------------------------------------------------
# Сводка версий
# ---------------------------------------------------------------------------


async def test_summary_shows_purged_versions_with_the_marker(
    planning_client, auth_headers
) -> None:
    intact = await _load(planning_client, auth_headers, year=2026)
    purged = await _load(planning_client, auth_headers, year=2027)
    await _purge(planning_client, auth_headers, purged)

    r = await planning_client.get(BATCHES_URL, params={"limit": 3}, headers=auth_headers)

    assert r.status_code == 200, r.text
    markers = {b["id"]: b["rows_purged_at"] for b in r.json()["batches"]}
    assert purged in markers, "очищенная версия обязана остаться в журнале загрузок"
    assert markers[purged] is not None
    assert markers[intact] is None


async def test_summary_of_intact_versions_is_unchanged(planning_client, auth_headers) -> None:
    """Добавление поля обратно совместимо: у версии без очистки признак пуст, остальное как было."""
    batch = await _load(planning_client, auth_headers)

    r = await planning_client.get(BATCHES_URL, params={"limit": 1}, headers=auth_headers)

    summary = r.json()["batches"][0]
    assert summary["id"] == batch
    assert summary["rows_purged_at"] is None
    assert summary["row_count"] == 3


# ---------------------------------------------------------------------------
# Строки
# ---------------------------------------------------------------------------


async def test_rows_of_a_purged_version_are_not_returned_and_are_named(
    planning_client, auth_headers
) -> None:
    """Ни в `items`, ни в `total` — и обязательно НАЗВАНЫ в `purged_batch_ids`."""
    intact = await _load(planning_client, auth_headers, year=2026)
    purged = await _load(planning_client, auth_headers, year=2027)
    await _purge(planning_client, auth_headers, purged)

    r = await planning_client.get(
        ROWS_URL, params={"batch_ids": f"{intact},{purged}", "limit": 100}, headers=auth_headers
    )

    assert r.status_code == 200, "отказ ударил бы по целой версии из той же выборки"
    body = r.json()
    assert body["purged_batch_ids"] == [purged]
    assert body["total"] == 3, "total считается тем же правилом, что и страница"
    assert {row["load_batch_id"] for row in body["items"]} == {intact}


async def test_rows_of_a_version_being_purged_are_withheld_too(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Отметка стоит, строки ЕЩЁ ЕСТЬ — и всё равно не отдаются.

    Это и есть проверка того, что условие стоит на признаке, а не на «строк нет». Иначе между
    порциями `/batches/rows` молча отдавал бы ЧАСТЬ строк версии как её полный набор.
    """
    batch = await _load(planning_client, auth_headers)
    await _mark_purging_without_deleting(planning_sessionmaker, batch)

    r = await planning_client.get(
        ROWS_URL, params={"batch_ids": str(batch), "limit": 100}, headers=auth_headers
    )

    body = r.json()
    assert body["purged_batch_ids"] == [batch]
    assert body["total"] == 0
    assert body["items"] == []
    # А строки при этом в регистре ЕСТЬ — иначе тест не отличал бы «условие на признаке» от
    # «условие на пустоте» и остался бы зелёным, даже если бы строки исчезли (S4 ревью).
    async with planning_sessionmaker() as session:
        rows_still_in_registry = await session.scalar(
            select(func.count())
            .select_from(PlanOutputFact)
            .where(PlanOutputFact.load_batch_id == batch)
        )
    assert rows_still_in_registry == 3, "строки обязаны остаться: проверяется условие на ПРИЗНАКЕ"


async def test_rows_response_names_no_purged_versions_when_there_are_none(
    planning_client, auth_headers
) -> None:
    """Пустое перечисление ЗНАЧИМО: «очищенных версий в выборке нет»."""
    batch = await _load(planning_client, auth_headers)

    r = await planning_client.get(
        ROWS_URL, params={"batch_ids": str(batch), "limit": 100}, headers=auth_headers
    )

    assert r.json()["purged_batch_ids"] == []
    assert r.json()["total"] == 3


# ---------------------------------------------------------------------------
# Выгрузка
# ---------------------------------------------------------------------------


async def test_export_carries_a_sheet_naming_purged_versions(
    planning_client, auth_headers
) -> None:
    intact = await _load(planning_client, auth_headers, year=2026)
    purged = await _load(planning_client, auth_headers, year=2027)
    await _purge(planning_client, auth_headers, purged)

    r = await planning_client.get(
        EXPORT_URL, params={"batch_ids": f"{intact},{purged}"}, headers=auth_headers
    )

    assert r.status_code == 200, r.text
    workbook = load_workbook(BytesIO(r.content))
    assert PURGED_SHEET_TITLE in workbook.sheetnames
    sheet = workbook[PURGED_SHEET_TITLE]
    assert sheet.cell(row=1, column=1).value == "Версия"
    assert sheet.cell(row=2, column=1).value == purged
    assert sheet.cell(row=2, column=3).value == 3, "объявленное при загрузке число строк"
    assert sheet.cell(row=2, column=4).value is not None, "момент очистки"
    assert sheet.max_row == 2, "в выборке очищена ровно одна версия"


async def test_export_main_sheet_is_not_shifted_by_the_appendix(
    planning_client, auth_headers
) -> None:
    """Основной лист остаётся плоской таблицей: шапка на первой строке, данные со второй.

    Ради этого приложение и сделано отдельным листом: примечание внутри основного сдвинуло бы
    индексы и сломало любой оффлайн-разбор файла.
    """
    intact = await _load(planning_client, auth_headers, year=2026)
    purged = await _load(planning_client, auth_headers, year=2027)
    await _purge(planning_client, auth_headers, purged)

    r = await planning_client.get(
        EXPORT_URL, params={"batch_ids": f"{intact},{purged}"}, headers=auth_headers
    )

    workbook = load_workbook(BytesIO(r.content))
    main = workbook.worksheets[0]
    assert main.title != PURGED_SHEET_TITLE, "приложение обязано быть ВТОРЫМ листом"
    assert main.cell(row=1, column=1).value == "Версия"
    assert main.max_row == 4, "шапка + 3 строки целой версии"
    assert {main.cell(row=i, column=1).value for i in range(2, 5)} == {intact}


async def test_export_without_purged_versions_has_no_appendix(
    planning_client, auth_headers
) -> None:
    """Лишний пустой лист в каждом файле был бы шумом; его отсутствие здесь — утверждение."""
    batch = await _load(planning_client, auth_headers)

    r = await planning_client.get(
        EXPORT_URL, params={"batch_ids": str(batch)}, headers=auth_headers
    )

    workbook = load_workbook(BytesIO(r.content))
    assert PURGED_SHEET_TITLE not in workbook.sheetnames
    assert len(workbook.sheetnames) == 1


# ---------------------------------------------------------------------------
# Сверка очищенной версии (M1 ревью): отказ, а не правдоподобный отчёт
# ---------------------------------------------------------------------------


async def test_reconcile_of_a_purged_version_is_refused(
    planning_client, auth_headers
) -> None:
    """Сверка очищенной версии обязана отказывать ЯВНО (`409`), а не выдавать отчёт.

    Без этой проверки было два неверных исхода, и оба хуже отказа: у полностью очищенной версии
    сверка не находила ни одной строки и жаловалась на «несогласованный набор показателей» —
    оператор искал бы рассинхрон данных там, где его нет; у версии, которая ОЧИЩАЕТСЯ (отметка
    стоит, часть строк ещё есть), сверка сравнивала бы файл с частично разрушенным регистром и
    выдавала правдоподобный отчёт о расхождениях без указания причины. Ровно то «неполное как
    полное», против которого написана F10, только на другом пути чтения.
    """
    batch = await _load(planning_client, auth_headers)
    await _purge(planning_client, auth_headers, batch)

    r = await planning_client.post(
        "/api/v1/fin-plan/plan-output/reconcile",
        files={
            "file": ("purge.xlsx", workbook_bytes(operational_fixture_cells()), XLSX_MIME),
        },
        data={"load_batch_id": str(batch)},
        headers=auth_headers,
    )

    assert r.status_code == 409, r.text
    assert "удалены" in r.json()["detail"]


async def test_reconcile_of_a_version_being_purged_is_refused_too(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Отметка стоит, строки ЕЩЁ ЕСТЬ — сверка всё равно отказывает.

    Это опаснее полностью очищенной версии: там сверка падала на «нет показателя», здесь она
    сравнила бы файл с половиной регистра и вернула бы отчёт, выглядящий содержательным.
    """
    batch = await _load(planning_client, auth_headers)
    await _mark_purging_without_deleting(planning_sessionmaker, batch)

    r = await planning_client.post(
        "/api/v1/fin-plan/plan-output/reconcile",
        files={
            "file": ("purge.xlsx", workbook_bytes(operational_fixture_cells()), XLSX_MIME),
        },
        data={"load_batch_id": str(batch)},
        headers=auth_headers,
    )

    assert r.status_code == 409, r.text


async def test_reconcile_of_an_intact_version_still_works(
    planning_client, auth_headers
) -> None:
    """Обратная сторона отказа: у НЕочищенной версии сверка работает как раньше.

    Без этой проверки предыдущие две прошли бы и в случае, если бы `reconcile` начал отказывать
    всем подряд.
    """
    batch = await _load(planning_client, auth_headers)

    r = await planning_client.post(
        "/api/v1/fin-plan/plan-output/reconcile",
        files={
            "file": ("purge.xlsx", workbook_bytes(operational_fixture_cells()), XLSX_MIME),
        },
        data={"load_batch_id": str(batch)},
        headers=auth_headers,
    )

    assert r.status_code == 200, r.text


async def test_purged_version_is_visible_without_filter_and_invisible_with_indicator_filter(
    planning_client, auth_headers
) -> None:
    """НАЗВАННОЕ ограничение (S1 ревью), а не случайность: фильтр по показателю её не находит.

    Показатель версии не хранится — он выводится из её строк (F9.3, Р9), а у очищенной версии строк
    нет. Поэтому в нефильтрованной сводке версия ЕСТЬ (с признаком и пустым списком показателей), а
    в выборке по конкретному показателю её нет.

    Тест закрепляет ОБА факта. Первый — требование FR-017 («не скрывать»). Второй — сознательное
    ограничение: альтернатива «пропускать очищенную версию через любой фильтр» утверждала бы про
    неё показатель, которого никто не знает, а хранить показатель на версии значило бы отменить
    решение F9.3. Если поведение когда-нибудь поменяют осознанно — этот тест покажет, что меняют.
    """
    purged = await _load(planning_client, auth_headers)
    await _purge(planning_client, auth_headers, purged)

    unfiltered = await planning_client.get(
        BATCHES_URL, params={"limit": 3}, headers=auth_headers
    )
    filtered = await planning_client.get(
        BATCHES_URL,
        params={"limit": 3, "indicator_code": "План выпуска"},
        headers=auth_headers,
    )

    unfiltered_summary = {b["id"]: b for b in unfiltered.json()["batches"]}
    assert purged in unfiltered_summary, "FR-017: без фильтра версия обязана быть видна"
    assert unfiltered_summary[purged]["rows_purged_at"] is not None
    assert unfiltered_summary[purged]["indicator_codes"] == [], (
        "показатель выводится из строк, а строк нет — списку положено быть пустым"
    )
    assert purged not in {b["id"] for b in filtered.json()["batches"]}, (
        "названное ограничение: фильтр по показателю очищенную версию не находит"
    )

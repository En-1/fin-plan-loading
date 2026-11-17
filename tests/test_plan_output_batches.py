"""Просмотр и выгрузка загруженных версий (F7.1) — GET /batches, /batches/rows, /batches/export.

specs/006-prosmotr-vygruzka-planov/contracts/*: резолв «последних N» → сводки с закреплёнными
`id`; постраничные строки по закреплённым `id` (join к `dict_analytic_group` для наименования);
выгрузка `.xlsx` того же набора без пагинации. Только чтение — БД тестов не меняется этими
вызовами (кроме одного намеренного прямого `INSERT` — см. `test_batches_summary_reflects_
multiple_indicators_when_ambiguous`, F9.3).

F9.3 (specs/012-interfeys-mery-vid-dogovora): меры/вид договора/показатель в таблице и выгрузке —
`contracts/api-additions.md`.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from io import BytesIO

from openpyxl import load_workbook
from sqlalchemy import insert

from app.planning.layouts import INDICATOR_CODE
from db.models import PlanOutputFact
from tests.fixtures_planning import (
    flat_output_annual_fixture_cells,
    operational_fixture_cells,
    sales_fixture_cells,
    sales_fixture_same_tuple_different_contract_type_cells,
    workbook_bytes,
)

LOAD_URL = "/api/v1/fin-plan/plan-output/load"
BATCHES_URL = "/api/v1/fin-plan/plan-output/batches"
ROWS_URL = "/api/v1/fin-plan/plan-output/batches/rows"
EXPORT_URL = "/api/v1/fin-plan/plan-output/batches/export"

XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _upload(cells: dict[str, object], filename: str = "test.xlsx") -> dict:
    return {"file": (filename, workbook_bytes(cells), XLSX_MIME)}


async def _load_canon(client, auth_headers) -> dict:
    """Годовой плоский «План выпуска» (F11.1) — 9 листовых фактов, тот же состав направлений/
    групп, что и бывший блочный канон (specs/014-mass-fine-measure)."""
    r = await client.post(
        LOAD_URL,
        files=_upload(flat_output_annual_fixture_cells()),
        data={"year": "2026", "plan_kind": "Годовой"},
        headers=auth_headers,
    )
    assert r.status_code == 201, r.text
    return r.json()


async def _load_operational(client, auth_headers) -> dict:
    r = await client.post(
        LOAD_URL,
        files=_upload(operational_fixture_cells()),
        data={"year": "2026", "plan_kind": "Оперативный"},
        headers=auth_headers,
    )
    assert r.status_code == 201, r.text
    return r.json()


async def _load_sales(client, auth_headers, cells: dict[str, object] | None = None) -> dict:
    """Загрузить годовой «План продаж» (плоская раскладка, F9.2) — три меры + вид договора."""
    r = await client.post(
        LOAD_URL,
        files=_upload(cells if cells is not None else sales_fixture_cells()),
        data={"year": "2026", "plan_kind": "Годовой", "indicator": "План продаж"},
        headers=auth_headers,
    )
    assert r.status_code == 201, r.text
    return r.json()


async def _seed_three_batches(client, auth_headers) -> tuple[int, int, int]:
    """batch1 (Годовой, 9 строк) → batch2 (Оперативный, 3 строки) → batch3 (Годовой, 9 строк)."""
    b1 = await _load_canon(client, auth_headers)
    b2 = await _load_operational(client, auth_headers)
    b3 = await _load_canon(client, auth_headers)
    return b1["load_batch_id"], b2["load_batch_id"], b3["load_batch_id"]


# --- GET /batches ---------------------------------------------------------------


async def test_batches_default_limit_returns_latest_one(planning_client, auth_headers):
    _b1, _b2, b3 = await _seed_three_batches(planning_client, auth_headers)

    r = await planning_client.get(BATCHES_URL, headers=auth_headers)
    assert r.status_code == 200
    batches = r.json()["batches"]
    assert len(batches) == 1
    assert batches[0]["id"] == b3
    assert batches[0]["row_count"] == 9
    assert batches[0]["param_plan_kind"] == "Годовой"


async def test_batches_limit_orders_newest_first(planning_client, auth_headers):
    b1, b2, b3 = await _seed_three_batches(planning_client, auth_headers)

    r = await planning_client.get(f"{BATCHES_URL}?limit=3", headers=auth_headers)
    assert r.status_code == 200
    ids = [b["id"] for b in r.json()["batches"]]
    assert ids == [b3, b2, b1]


async def test_batches_limit_out_of_range_returns_422(planning_client, auth_headers):
    r = await planning_client.get(f"{BATCHES_URL}?limit=4", headers=auth_headers)
    assert r.status_code == 422


async def test_batches_empty_when_no_uploads(client, auth_headers):
    """БД без загрузок (фикстура `client`) — пустой список, не ошибка."""
    r = await client.get(BATCHES_URL, headers=auth_headers)
    assert r.status_code == 200
    assert r.json() == {"batches": []}


async def test_batches_requires_auth(planning_client):
    r = await planning_client.get(BATCHES_URL)
    assert r.status_code == 401


async def test_batches_plan_kind_filter_picks_latest_matching_not_latest_overall(
    planning_client, auth_headers
):
    """FR-008: `limit` считается СРЕДИ подходящих версий, а не среди всех с отбрасыванием.

    Порядок загрузки: b1=Годовой, b2=Годовой, b3=Оперативный (последняя). Наивный «взять
    последнюю 1, потом отфильтровать» дал бы ПУСТО (b3 не годовой); правильный порядок — b2.
    """
    b1 = (await _load_canon(planning_client, auth_headers))["load_batch_id"]
    b2 = (await _load_canon(planning_client, auth_headers))["load_batch_id"]
    _b3 = (await _load_operational(planning_client, auth_headers))["load_batch_id"]

    r = await planning_client.get(f"{BATCHES_URL}?limit=1&plan_kind=Годовой", headers=auth_headers)
    assert r.status_code == 200
    batches = r.json()["batches"]
    assert len(batches) == 1
    assert batches[0]["id"] == b2
    assert b1 != b2  # sanity: два разных батча Годовой существуют


async def test_batches_indicator_filter_matches_existing_indicator(planning_client, auth_headers):
    _b1, _b2, b3 = await _seed_three_batches(planning_client, auth_headers)

    r = await planning_client.get(
        f"{BATCHES_URL}?indicator_code={INDICATOR_CODE}", headers=auth_headers
    )
    assert r.status_code == 200
    assert r.json()["batches"][0]["id"] == b3


async def test_batches_indicator_filter_unknown_returns_empty_not_error(
    planning_client, auth_headers
):
    """Edge case спеки: показатель без версий → пустой результат, не ошибка."""
    await _seed_three_batches(planning_client, auth_headers)

    r = await planning_client.get(
        f"{BATCHES_URL}?indicator_code=Нет такого показателя", headers=auth_headers
    )
    assert r.status_code == 200
    assert r.json() == {"batches": []}


# --- GET /batches/rows -----------------------------------------------------------


async def test_rows_paginates_and_sums_total_across_batches(planning_client, auth_headers):
    b1, b2, _b3 = await _seed_three_batches(planning_client, auth_headers)

    r = await planning_client.get(
        f"{ROWS_URL}?batch_ids={b1},{b2}&limit=5&offset=0", headers=auth_headers
    )
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 12  # 9 (b1) + 3 (b2)
    assert body["limit"] == 5
    assert body["offset"] == 0
    assert len(body["items"]) == 5

    r2 = await planning_client.get(
        f"{ROWS_URL}?batch_ids={b1},{b2}&limit=5&offset=10", headers=auth_headers
    )
    assert r2.status_code == 200
    assert len(r2.json()["items"]) == 2  # хвост: 12 - 10


async def test_rows_include_analytic_group_name_via_join(planning_client, auth_headers):
    b1, _b2, _b3 = await _seed_three_batches(planning_client, auth_headers)

    r = await planning_client.get(f"{ROWS_URL}?batch_ids={b1}&limit=100", headers=auth_headers)
    assert r.status_code == 200
    items = r.json()["items"]
    assert len(items) == 9
    diamonds = next(i for i in items if i["analytic_group_code"] == "00001")
    assert diamonds["analytic_group_name"] == "Бриллианты"
    assert diamonds["load_batch_id"] == b1
    assert "loaded_at" in diamonds and diamonds["loaded_at"]
    # mass_g — строка (Decimal), как и в остальных ответах сервиса.
    assert isinstance(diamonds["mass_g"], str)


async def test_rows_unknown_batch_id_returns_404(planning_client, auth_headers):
    r = await planning_client.get(f"{ROWS_URL}?batch_ids=9999", headers=auth_headers)
    assert r.status_code == 404
    assert "9999" in r.json()["detail"]


async def test_rows_batch_ids_missing_returns_422(planning_client, auth_headers):
    r = await planning_client.get(ROWS_URL, headers=auth_headers)
    assert r.status_code == 422


async def test_rows_batch_ids_too_many_returns_422(planning_client, auth_headers):
    r = await planning_client.get(f"{ROWS_URL}?batch_ids=1,2,3,4", headers=auth_headers)
    assert r.status_code == 422


async def test_rows_batch_ids_non_numeric_returns_422(planning_client, auth_headers):
    r = await planning_client.get(f"{ROWS_URL}?batch_ids=abc", headers=auth_headers)
    assert r.status_code == 422


async def test_rows_requires_auth(planning_client):
    r = await planning_client.get(f"{ROWS_URL}?batch_ids=1")
    assert r.status_code == 401


async def test_rows_include_indicator_name_via_join(planning_client, auth_headers):
    b1, _b2, _b3 = await _seed_three_batches(planning_client, auth_headers)

    r = await planning_client.get(f"{ROWS_URL}?batch_ids={b1}&limit=1", headers=auth_headers)
    assert r.status_code == 200
    item = r.json()["items"][0]
    assert item["indicator_code"] == INDICATOR_CODE
    assert item["indicator_name"] == INDICATOR_CODE  # код совпадает с именем в текущем справочнике


async def test_rows_plan_kind_filter_excludes_other_batches_rows(planning_client, auth_headers):
    b1, b2, b3 = await _seed_three_batches(planning_client, auth_headers)

    r = await planning_client.get(
        f"{ROWS_URL}?batch_ids={b1},{b2},{b3}&limit=100&plan_kind=Годовой", headers=auth_headers
    )
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 18  # только b1+b3 (Годовой, по 9), b2 (Оперативный) исключён
    assert all(i["plan_kind_code"] == "Годовой" for i in body["items"])
    assert all(i["load_batch_id"] != b2 for i in body["items"])


async def test_rows_indicator_filter_matches_all_current_rows(planning_client, auth_headers):
    """Сегодня единственный показатель — фильтр по нему не сужает результат."""
    b1, _b2, _b3 = await _seed_three_batches(planning_client, auth_headers)

    r = await planning_client.get(
        f"{ROWS_URL}?batch_ids={b1}&limit=100&indicator_code={INDICATOR_CODE}",
        headers=auth_headers,
    )
    assert r.status_code == 200
    assert r.json()["total"] == 9


# --- GET /batches/export ---------------------------------------------------------


async def test_export_returns_full_set_regardless_of_pagination(planning_client, auth_headers):
    b1, b2, _b3 = await _seed_three_batches(planning_client, auth_headers)

    r = await planning_client.get(f"{EXPORT_URL}?batch_ids={b1},{b2}", headers=auth_headers)
    assert r.status_code == 200
    assert r.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    assert ".xlsx" in r.headers["content-disposition"]

    workbook = load_workbook(BytesIO(r.content))
    sheet = workbook.active
    header = [cell.value for cell in sheet[1]]
    # F9.3: «Вид договора» — безусловная колонка (research.md R10); меры — обе объявленные
    # показателю «План выпуска» (F11.1: масса и масса в чистоте), Р2/FR-006.
    assert header == [
        "Версия",
        "Батч-основа",  # F18
        "Дата загрузки",
        "Период",
        "Показатель",
        "Вид плана",
        "Направление",
        "Код группы",
        "Аналитическая группа",
        "Вид договора",
        "Масса, г",
        "Масса в чистоте, г",
    ]
    data_rows = list(sheet.iter_rows(min_row=2, values_only=True))
    assert len(data_rows) == 12  # 9 (b1) + 3 (b2) — ВСЕ строки, не одна страница


async def test_export_loaded_at_is_date_only_with_explicit_format(planning_client, auth_headers):
    """F7.2: время физически обнулено в значении (не только скрыто форматом), формат yyyy-mm-dd.

    `openpyxl` при ЧТЕНИИ всегда отдаёт `datetime` для дат (ограничение библиотеки — `from_excel`
    всегда добавляет к epoch `timedelta`), даже если при ЗАПИСИ передан `date`, — поэтому тип
    объекта не проверяем. Проверяем то, что действительно важно: время в значении — полночь
    (значит, исходное `loaded_at` с секундами реально отброшено при записи, а не просто скрыто
    форматом ячейки — смена формата в Excel показала бы «00:00:00», не настоящее время загрузки).
    """
    import datetime as dt

    b1 = (await _load_canon(planning_client, auth_headers))["load_batch_id"]

    r = await planning_client.get(f"{EXPORT_URL}?batch_ids={b1}", headers=auth_headers)
    assert r.status_code == 200

    workbook = load_workbook(BytesIO(r.content))
    sheet = workbook.active
    loaded_at_cell = sheet.cell(row=2, column=3)  # первая строка данных, колонка «Дата загрузки» (F18: после «Батч-основы»)
    assert loaded_at_cell.number_format == "yyyy-mm-dd"
    assert loaded_at_cell.value.time() == dt.time(0, 0, 0)


async def test_export_filters_match_rows_endpoint(planning_client, auth_headers):
    """FR-010: скачивание учитывает те же фильтры, что применены на экране."""
    b1, b2, b3 = await _seed_three_batches(planning_client, auth_headers)

    r = await planning_client.get(
        f"{EXPORT_URL}?batch_ids={b1},{b2},{b3}&plan_kind=Годовой", headers=auth_headers
    )
    assert r.status_code == 200
    workbook = load_workbook(BytesIO(r.content))
    sheet = workbook.active
    data_rows = list(sheet.iter_rows(min_row=2, values_only=True))
    assert len(data_rows) == 18  # только b1+b3 (Годовой), b2 (Оперативный) исключён
    plan_kind_col = 5  # Версия(0), Батч-основа(1), Дата загрузки(2), Период(3), Показатель(4), Вид плана(5)
    assert all(row[plan_kind_col] == "Годовой" for row in data_rows)


async def test_export_unknown_batch_id_returns_404(planning_client, auth_headers):
    r = await planning_client.get(f"{EXPORT_URL}?batch_ids=9999", headers=auth_headers)
    assert r.status_code == 404


async def test_export_requires_auth(planning_client):
    r = await planning_client.get(f"{EXPORT_URL}?batch_ids=1")
    assert r.status_code == 401


async def test_batch_rows_expose_contract_type(planning_client, auth_headers) -> None:
    """Строки версии отдают шестое измерение (F9.1).

    Без него две строки, различающиеся только видом договора, выглядят в таблице и выгрузке
    как дубль, и оператор «исправляет» несуществующую ошибку. Новые МЕРЫ здесь не проверяются:
    их показ — F9.3.
    """
    batch_id = (await _load_canon(planning_client, auth_headers))["load_batch_id"]

    response = await planning_client.get(
        f"{ROWS_URL}?batch_ids={batch_id}&limit=1", headers=auth_headers
    )

    assert response.status_code == 200, response.text
    row = response.json()["items"][0]
    assert row["contract_type_code"] == "С покупателем"


# --- F9.3: показатель версии в сводке /batches (REQ-7) ---------------------------


async def test_batches_summary_includes_indicator(planning_client, auth_headers) -> None:
    batch_id = (await _load_sales(planning_client, auth_headers))["load_batch_id"]

    r = await planning_client.get(f"{BATCHES_URL}?limit=1", headers=auth_headers)
    assert r.status_code == 200
    batch = r.json()["batches"][0]
    assert batch["id"] == batch_id
    assert batch["indicator_codes"] == ["План продаж"]
    assert batch["indicator_names"] == ["План продаж"]


async def test_batches_summary_reflects_multiple_indicators_when_ambiguous(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """FR-020: версия с рассинхроном показателей (штатная запись такого не допускает — строка
    сконструирована прямой вставкой) отдаёт ВСЕ встреченные показатели, а не первый попавшийся."""
    batch_id = (await _load_canon(planning_client, auth_headers))["load_batch_id"]  # «План выпуска»

    async with planning_sessionmaker() as session:
        await session.execute(
            insert(PlanOutputFact),
            [
                {
                    "period": date(2026, 1, 1),
                    "indicator_code": "План остатков",
                    "plan_kind_code": "Годовой",
                    "direction_code": "ВЭД",
                    "analytic_group_code": "00001",
                    "contract_type_code": "С покупателем",
                    "mass_g": Decimal("1.00"),
                    "load_batch_id": batch_id,
                }
            ],
        )
        await session.commit()

    r = await planning_client.get(f"{BATCHES_URL}?limit=1", headers=auth_headers)
    assert r.status_code == 200
    batch = r.json()["batches"][0]
    assert batch["id"] == batch_id
    assert set(batch["indicator_codes"]) == {"План выпуска", "План остатков"}
    assert len(batch["indicator_codes"]) == 2
    assert len(batch["indicator_names"]) == 2


# --- F9.3: все четыре меры в /batches/rows (REQ-3) --------------------------------


async def test_rows_measures_null_for_single_measure_indicator(planning_client, auth_headers) -> None:
    """Регрессия: показатель без выручки/маржи/оборачиваемости («План выпуска») — эти три меры
    всегда `null`; F11.1 добавил пятую (`mass_fine_g`), не одну из этих трёх."""
    b1, _b2, _b3 = await _seed_three_batches(planning_client, auth_headers)

    r = await planning_client.get(f"{ROWS_URL}?batch_ids={b1}&limit=100", headers=auth_headers)
    assert r.status_code == 200
    items = r.json()["items"]
    assert len(items) == 9
    assert all(i["mass_g"] is not None for i in items)
    assert all(
        i["revenue"] is None and i["margin"] is None and i["turnover_months"] is None
        for i in items
    )


async def test_rows_expose_mass_fine_g_value(planning_client, auth_headers) -> None:
    """F11.1 (найдено /speckit-verify, Н1): мера должна не только объявляться показателю, но и
    ДОЕЗЖАТЬ до представления — иначе оператор видит колонку, но не значение, которое сам загрузил.
    """
    b1, _b2, _b3 = await _seed_three_batches(planning_client, auth_headers)

    r = await planning_client.get(f"{ROWS_URL}?batch_ids={b1}&limit=100", headers=auth_headers)
    assert r.status_code == 200
    items = r.json()["items"]
    filled = next(
        i for i in items
        if i["direction_code"] == "ВЭД" and i["analytic_group_name"] == "Бриллианты"
        and i["period"] == "2026-01-01"
    )
    assert filled["mass_fine_g"] == "95.00"
    empty = next(
        i for i in items
        if i["direction_code"] == "ВЭД" and i["analytic_group_name"] == "Бриллианты"
        and i["period"] == "2026-02-01"
    )
    assert empty["mass_fine_g"] is None


async def test_rows_expose_sales_measures_and_null_is_not_zero(
    planning_client, auth_headers
) -> None:
    """Показатель с тремя мерами («План продаж») — заполненные и пустые ячейки различимы (Р6)."""
    batch_id = (await _load_sales(planning_client, auth_headers))["load_batch_id"]

    r = await planning_client.get(
        f"{ROWS_URL}?batch_ids={batch_id}&limit=100", headers=auth_headers
    )
    assert r.status_code == 200
    items = r.json()["items"]
    assert len(items) == 30
    # Ключ — (период, направление): заполняющие строки объёма используют шаг 7 дней от 2026-01-01
    # и иногда совпадают КАЛЕНДАРНОЙ датой с именованными строками (напр. i=2 → тоже 2026-01-15),
    # но всегда с другим направлением — натуральный ключ строки не нарушен, а вот словарь ТОЛЬКО
    # по периоду был бы неоднозначен.
    by_period_direction = {(item["period"], item["direction_code"]): item for item in items}

    row1 = by_period_direction[("2026-01-15", "ВЭД")]  # С покупателем, Бриллианты, 100, 250, 25
    assert row1["mass_g"] == "100.00"
    assert row1["revenue"] == "250.00"
    assert row1["margin"] == "25.00"
    assert row1["turnover_months"] is None  # показателю не объявлена вовсе

    row2 = by_period_direction[("2026-02-10", "ВЭД")]  # С давальцем, Массовка, 50, 120, -12.5
    assert row2["contract_type_code"] == "С давальцем"
    assert row2["margin"] == "-12.50"  # отрицательная маржа — валидное значение, не отказ

    row3 = by_period_direction[("2026-03-05", "Розница")]  # пустая ячейка выручки в источнике
    assert row3["revenue"] is None

    row4 = by_period_direction[("2026-04-20", "Розница")]  # пустая ячейка маржи в источнике
    assert row4["margin"] is None


# --- F9.3: состав колонок и имя файла в /batches/export (REQ-5) -------------------


async def test_export_single_indicator_gets_only_its_declared_measure_columns(
    planning_client, auth_headers
) -> None:
    b1, _b2, _b3 = await _seed_three_batches(planning_client, auth_headers)  # «План выпуска»

    r = await planning_client.get(f"{EXPORT_URL}?batch_ids={b1}", headers=auth_headers)
    assert r.status_code == 200
    workbook = load_workbook(BytesIO(r.content))
    header = [cell.value for cell in workbook.active[1]]
    # F11.1: «Плану выпуска» объявлены ДВЕ меры (масса, масса в чистоте) — не одна.
    assert header[-2:] == ["Масса, г", "Масса в чистоте, г"]
    assert "Выручка" not in header and "Маржа" not in header and "Оборачиваемость, мес" not in header
    # Имя файла — по слагу показателя (research.md R6), не «vypuska».
    assert "plan-vypusk-" in r.headers["content-disposition"]

    # Найдено /speckit-verify, Н1: колонка не должна быть вечно пустой — значение обязано
    # доехать до выгрузки, не только шапка.
    data_rows = list(workbook.active.iter_rows(min_row=2, values_only=True))
    fine_values = {row[-1] for row in data_rows}
    assert 95.0 in fine_values


async def test_export_sales_indicator_gets_its_three_measure_columns(
    planning_client, auth_headers
) -> None:
    batch_id = (await _load_sales(planning_client, auth_headers))["load_batch_id"]

    r = await planning_client.get(f"{EXPORT_URL}?batch_ids={batch_id}", headers=auth_headers)
    assert r.status_code == 200
    header = [cell.value for cell in load_workbook(BytesIO(r.content)).active[1]]
    assert header[-3:] == ["Масса, г", "Выручка", "Маржа"]
    assert "Оборачиваемость, мес" not in header  # не объявлена «Плану продаж»
    assert "plan-prodazhi-" in r.headers["content-disposition"]


async def test_export_mixed_indicators_gets_all_five_measure_columns(
    planning_client, auth_headers
) -> None:
    """Р4: смешанная выборка (разные показатели) — все пять мер (F11.1: +«Масса в чистоте, г»),
    имя файла нейтрально."""
    b_vypusk = (await _load_canon(planning_client, auth_headers))["load_batch_id"]
    b_sales = (await _load_sales(planning_client, auth_headers))["load_batch_id"]

    r = await planning_client.get(
        f"{EXPORT_URL}?batch_ids={b_vypusk},{b_sales}", headers=auth_headers
    )
    assert r.status_code == 200
    header = [cell.value for cell in load_workbook(BytesIO(r.content)).active[1]]
    assert header[-5:] == [
        "Масса, г", "Выручка", "Маржа", "Оборачиваемость, мес", "Масса в чистоте, г",
    ]

    data_rows = list(load_workbook(BytesIO(r.content)).active.iter_rows(min_row=2, values_only=True))
    assert len(data_rows) == 9 + 30
    # Строка «Плана выпуска» несёт массу (и, где заполнено, чистоту), но пустые выручку/маржу/
    # оборачиваемость (Р6, не 0). Первая по сортировке (период/направление/группа) — ВЭД/
    # Бриллианты/январь, та же строка, что несёт mass_fine_g=95.00 (flat_output_annual_fixture_
    # cells) — найдено /speckit-verify Н1: значение обязано доехать, не только пустая ячейка.
    vypusk_row = next(row for row in data_rows if row[4] == "План выпуска")  # F18: +1 колонка
    assert vypusk_row[-4] is None and vypusk_row[-3] is None and vypusk_row[-2] is None
    assert vypusk_row[-1] == 95.0

    disposition = r.headers["content-disposition"]
    assert "plan-vypusk" not in disposition and "plan-prodazhi" not in disposition


async def test_export_distinguishes_rows_differing_only_by_contract_type(
    planning_client, auth_headers
) -> None:
    """Воспроизводит версию 12 боевого контура (task-spec F9.3): без колонки «Вид договора» два
    факта на одном сочетании прочих измерений выглядели бы как дубль."""
    batch_id = (
        await _load_sales(
            planning_client,
            auth_headers,
            cells=sales_fixture_same_tuple_different_contract_type_cells(),
        )
    )["load_batch_id"]

    r = await planning_client.get(f"{EXPORT_URL}?batch_ids={batch_id}", headers=auth_headers)
    assert r.status_code == 200
    header = [cell.value for cell in load_workbook(BytesIO(r.content)).active[1]]
    contract_type_col = header.index("Вид договора")
    mass_col = header.index("Масса, г")

    data_rows = list(load_workbook(BytesIO(r.content)).active.iter_rows(min_row=2, values_only=True))
    assert len(data_rows) == 2
    contract_types = {row[contract_type_col] for row in data_rows}
    assert contract_types == {"С давальцем", "С покупателем"}
    masses = {row[mass_col] for row in data_rows}
    assert masses == {400.0, 0.0}


async def test_export_sheet_title_reflects_indicator(planning_client, auth_headers) -> None:
    """Найдено /speckit-verify (З-2): лист выгрузки не должен всегда называться «План выпуска»."""
    batch_id = (await _load_sales(planning_client, auth_headers))["load_batch_id"]

    r = await planning_client.get(f"{EXPORT_URL}?batch_ids={batch_id}", headers=auth_headers)
    assert r.status_code == 200
    assert load_workbook(BytesIO(r.content)).active.title == "План продаж"


async def test_export_sheet_title_neutral_for_mixed_indicators(
    planning_client, auth_headers
) -> None:
    b_vypusk = (await _load_canon(planning_client, auth_headers))["load_batch_id"]
    b_sales = (await _load_sales(planning_client, auth_headers))["load_batch_id"]

    r = await planning_client.get(
        f"{EXPORT_URL}?batch_ids={b_vypusk},{b_sales}", headers=auth_headers
    )
    assert r.status_code == 200
    assert load_workbook(BytesIO(r.content)).active.title == "Планы"


async def test_export_row_count_matches_rows_total(planning_client, auth_headers) -> None:
    """Инвариант «показанное == скачанное» (F7.1) держится и с новыми колонками (readiness п.8)."""
    batch_id = (await _load_sales(planning_client, auth_headers))["load_batch_id"]

    rows_response = await planning_client.get(
        f"{ROWS_URL}?batch_ids={batch_id}&limit=1", headers=auth_headers
    )
    total = rows_response.json()["total"]

    export_response = await planning_client.get(
        f"{EXPORT_URL}?batch_ids={batch_id}", headers=auth_headers
    )
    data_rows = list(
        load_workbook(BytesIO(export_response.content)).active.iter_rows(
            min_row=2, values_only=True
        )
    )
    assert len(data_rows) == total == 30

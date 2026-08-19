"""Просмотр и выгрузка загруженных версий (F7.1) — GET /batches, /batches/rows, /batches/export.

specs/006-prosmotr-vygruzka-planov/contracts/*: резолв «последних N» → сводки с закреплёнными
`id`; постраничные строки по закреплённым `id` (join к `dict_analytic_group` для наименования);
выгрузка `.xlsx` того же набора без пагинации. Только чтение — БД тестов не меняется этими вызовами.
"""
from __future__ import annotations

from io import BytesIO

from openpyxl import load_workbook

from app.planning.layouts import INDICATOR_CODE
from tests.fixtures_planning import (
    annual_fixture_canon_cells,
    operational_fixture_cells,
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
    r = await client.post(
        LOAD_URL,
        files=_upload(annual_fixture_canon_cells()),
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
    assert header == [
        "Версия",
        "Дата загрузки",
        "Период",
        "Показатель",
        "Вид плана",
        "Направление",
        "Код группы",
        "Аналитическая группа",
        "Масса, г",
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
    loaded_at_cell = sheet.cell(row=2, column=2)  # первая строка данных, колонка «Дата загрузки»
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
    plan_kind_col = 4  # Версия(0), Дата загрузки(1), Период(2), Показатель(3), Вид плана(4)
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

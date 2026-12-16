"""Снимок операндов экрана «План выпуска» (Э2-1, REQ-2 брифа 024).

Агрегирующий GET `/planning/release-plan`: одна сессия чтения, согласованный ответ —
слепок-основа (последний принятый `summary`), факты по видам ФД §2 с PQ-маппингом
каналов, действующие declared-входы, базис/годовой планы и справочники групп.

032/П.2: входы — ТОЛЬКО текущего формирования (пара базис × слепок): пачки метки
плюс, в коррекции, набор входов экранной записи версии; пачки без метки — аудит.
`unsaved_formations` — пары с правками «между планами» (индикатор 032/П.3).

Проверяется NULL-политика (отсутствие операнда — отсутствие записи, не «0.000»),
состав фактов (`Коррект` и виды вне ФД §2 не входят; окно режет и факты, и входы),
селект базиса (вычищенные версии не предлагаются), детерминизм повторного запроса и
read-only (состояние регистра до и после серии запросов совпадает).

PQ-фильтры `Биром = 1` и «склад без „емонт"/„секц"» здесь НЕ проверяются: колонок в
регистре захвата нет вовсе (контракт §4.1 — 9 колонок summary), это фильтры апстрима,
данные приходят уже отфильтрованными (расхождение с брифом REQ-2, передано
планирующему чату). Фильтр «группа ≠ null» проверяется прямым DML: приём захвата
группу требует, фильтр — защита от вставки в обход контракта.
"""
from __future__ import annotations

import json
from datetime import date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.capture.models import GRAIN_SUMMARY
from db.models import (
    CaptureBatch,
    CaptureRow,
    DeclaredInputBatch,
    DeclaredInputRow,
    LoadBatch,
    PlanOutputFact,
    PlanVersion,
    PlanVersionInput,
)
from tests.fixtures_capture import gzip_bytes, make_meta, rows_to_csv, upload_files

BASE = "/api/v1/fin-plan/planning/release-plan"
CAPTURE_LOAD_URL = "/api/v1/fin-plan/capture/load"
DECLARED_LOAD_URL = "/api/v1/fin-plan/declared-inputs/load"

#: Окно тестов: 2026-12 … 2027-02 (горизонт 3).
PARAMS = {"start": "2026-12-01", "horizon": 3}

NEW_AS_OF = datetime(2026, 11, 17, 9, 40, 0)
OLD_AS_OF = datetime(2026, 11, 10, 6, 0, 0)


def _summary_row(
    *,
    period: str,
    channel: str,
    group: str,
    name: str,
    source: str,
    mass: str,
    davalka: bool = False,
) -> dict[str, str]:
    """Строка `summary` в CSV-представлении: единственная мера — mass_g."""
    return {
        "period": period,
        "channel": channel,
        "analytic_group_code": group,
        "analytic_group_name": name,
        "source_code": source,
        "contract_type_d": "1" if davalka else "0",
        "use_flag": "1",
        "qty_pcs": "1.000",
        "mass_g": mass,
    }


#: Свежий слепок: все каналы PQ (в сыром виде), все виды ФД §2 + два вне состава
#: (Коррект, ОстаткиНепр), один код группы вне словаря и одна строка вне окна.
NEW_ROWS: list[dict[str, str]] = [
    _summary_row(period="2026-12-01", channel="ВЭД", group="00001", name="Бриллианты", source="ЗаяУтв", mass="100.500"),
    _summary_row(period="2026-12-01", channel="ВЭД", group="00001", name="Бриллианты", source="ЗаяУтв", mass="50.250", davalka=True),
    _summary_row(period="2026-12-01", channel="ВЭД", group="00001", name="Бриллианты", source="ЗаяНеСогл", mass="10.000"),
    _summary_row(period="2026-12-01", channel="ВЭД", group="00001", name="Бриллианты", source="Остатки", mass="7.750"),
    _summary_row(period="2026-12-01", channel="ВЭД", group="00001", name="Бриллианты", source="ФактПлан", mass="80.000"),
    _summary_row(period="2026-12-01", channel="ВЭД", group="00001", name="Бриллианты", source="ФактБрак", mass="5.000"),
    # Вне состава фактов экрана (ФД §2): не входят ни в ответ, ни в суммы.
    _summary_row(period="2026-12-01", channel="ВЭД", group="00001", name="Бриллианты", source="Коррект", mass="999.000"),
    _summary_row(period="2026-12-01", channel="ВЭД", group="00001", name="Бриллианты", source="ОстаткиНепр", mass="888.000"),
    _summary_row(period="2027-01-01", channel="Розн", group="00006", name="Серебро", source="ЗаяУтв", mass="30.000", davalka=True),
    # Уже-маппенное имя канала проходит как есть (маппинг идемпотентен).
    _summary_row(period="2027-01-01", channel="Розница", group="00005", name="Цепи", source="ЗаяУтв", mass="20.000"),
    _summary_row(period="2027-02-01", channel="Сетевики+ТМ", group="00002", name="Массовка", source="Остатки", mass="9.000"),
    _summary_row(period="2026-12-01", channel="Суриков", group="00007", name="Серебро цепи", source="ЗаяУтв", mass="11.000"),
    _summary_row(period="2026-12-01", channel="Выст", group="00003", name="Обручалка - бескаменка", source="ФактПлан", mass="4.000"),
    _summary_row(period="2026-12-01", channel="ОСП", group="00003", name="Обручалка - бескаменка", source="ФактБрак", mass="1.000"),
    _summary_row(period="2026-12-01", channel="Казахстан", group="00004", name="Обручальные кольца с брил", source="ЗаяУтв", mass="6.000"),
    _summary_row(period="2026-12-01", channel="Е-ком", group="99001", name="Новая группа без словаря", source="ЗаяУтв", mass="2.000"),
    # Вне окна (2027-06): NULL-политика месяца — записи не будет, не ноль.
    _summary_row(period="2027-06-01", channel="ВЭД", group="00001", name="Бриллианты", source="ЗаяУтв", mass="777.000"),
]

#: Старый слепок того же зерна: свежий обязан затмить его (и его массы — не в ответе).
OLD_ROWS: list[dict[str, str]] = [
    _summary_row(period="2026-12-01", channel="ВЭД", group="00001", name="Бриллианты", source="ЗаяУтв", mass="1.000"),
    _summary_row(period="2026-12-01", channel="Розн", group="00005", name="Цепи", source="ЗаяУтв", mass="2.000"),
]


def _plan_row(
    batch_id: int,
    *,
    period: str,
    direction: str,
    group: str,
    mass: str | None,
    indicator: str = "План выпуска",
) -> PlanOutputFact:
    kind = "Оперативный" if batch_id < 200 else "Годовой"
    return PlanOutputFact(
        load_batch_id=batch_id,
        period=date.fromisoformat(period),
        indicator_code=indicator,
        plan_kind_code=kind,
        direction_code=direction,
        analytic_group_code=group,
        contract_type_code="С покупателем",
        mass_g=None if mass is None else Decimal(mass),
    )


def _batch(batch_id: int, *, kind: str, loaded_at: datetime, capture_id: int, purged: datetime | None = None, year: int = 2027) -> LoadBatch:
    return LoadBatch(
        id=batch_id,
        loaded_at=loaded_at,
        loaded_by="op@karatov.co",
        source_file=f"{kind.lower()}-{batch_id}.xlsx",
        param_year=year,
        param_plan_kind=kind,
        as_of=loaded_at.date(),
        row_count=1,
        status="succeeded",
        capture_id=capture_id,
        rows_purged_at=purged,
    )


def _declared_row(new_capture_id: int, **overrides) -> dict:
    values = {
        "period": "2026-12-01",
        "request_period": "2026-12-01",
        "direction_code": "Розница",
        "analytic_group_code": "00005",
        "mass_g": "34.000",
        "origin": "manual",
        "capture_id": new_capture_id,
        "load_batch_id": 102,
        "external_ref": "экран 024: правка",
    }
    values.update(overrides)
    return values


async def _publish(
    client, headers, rows: list[dict[str, str]], *, as_of: datetime, fingerprint: str
) -> int:
    meta = make_meta(rows, GRAIN_SUMMARY, as_of=as_of, fingerprint=fingerprint)
    rows_gz = gzip_bytes(rows_to_csv(rows, GRAIN_SUMMARY))
    response = await client.post(
        CAPTURE_LOAD_URL, headers=headers, files=upload_files(json.dumps(meta, ensure_ascii=False), rows_gz)
    )
    assert response.status_code == 201, response.text
    return response.json()["capture_id"]


async def _declare(
    client,
    headers,
    client_ref: str,
    rows: list[dict],
    formation: tuple[int, int] | None = None,
) -> int:
    """Записать пачку; `formation` — метка (базис, слепок) формирования (032/П.1);
    None — пачка БЕЗ метки (до-032, 032/П.5 — только аудит)."""
    document: dict = {"client_ref": client_ref, "rows": rows}
    if formation is not None:
        document["basis_batch_id"], document["capture_id"] = formation
    response = await client.post(DECLARED_LOAD_URL, headers=headers, json=document)
    assert response.status_code == 200, response.text
    return response.json()["batch_id"]


@pytest.fixture
async def screen(planning_client, auth_headers, planning_sessionmaker):
    """Полный мир экрана: два слепка, семь версий плана, пять пачек declared-входов.

    Версии плана: 100/101 — оперативные (свежее 101), 102 — свежайшая, но вычищенная
    (не предлагается, строки не читаются); 200/203 — годовые с «План выпуска», 201 —
    годовая вычищенная, 202 — свежайшая годовая БЕЗ «План выпуска» (только «План
    продаж»): годовым становится 203, а не 202.
    """
    old_id = await _publish(planning_client, auth_headers, OLD_ROWS, as_of=OLD_AS_OF, fingerprint="1" * 64)
    new_id = await _publish(planning_client, auth_headers, NEW_ROWS, as_of=NEW_AS_OF, fingerprint="2" * 64)

    async with planning_sessionmaker() as session:
        session.add_all(
            [
                _batch(100, kind="Оперативный", loaded_at=datetime(2026, 11, 1, 8, 0), capture_id=new_id),
                _batch(101, kind="Оперативный", loaded_at=datetime(2026, 11, 20, 8, 0), capture_id=new_id),
                _batch(102, kind="Оперативный", loaded_at=datetime(2026, 11, 25, 8, 0), capture_id=new_id, purged=datetime(2026, 11, 26, 3, 0)),
                _batch(200, kind="Годовой", loaded_at=datetime(2026, 2, 1, 8, 0), capture_id=None),
                _batch(201, kind="Годовой", loaded_at=datetime(2026, 3, 1, 8, 0), capture_id=None, purged=datetime(2026, 3, 2, 3, 0)),
                _batch(202, kind="Годовой", loaded_at=datetime(2026, 4, 1, 8, 0), capture_id=None),
                _batch(203, kind="Годовой", loaded_at=datetime(2026, 5, 1, 8, 0), capture_id=None),
            ]
        )
        session.add_all(
            [
                _plan_row(100, period="2026-12-01", direction="ВЭД", group="00001", mass="111.11"),
                _plan_row(100, period="2027-01-01", direction="ВЭД", group="00001", mass="55.55"),
                _plan_row(101, period="2026-12-01", direction="ВЭД", group="00001", mass="222.22"),
                # NULL-масса при том же показателе (несёт только mass_fine): не операнд.
                _plan_row(101, period="2026-12-01", direction="Розница", group="00002", mass=None),
                _plan_row(101, period="2027-01-01", direction="ВЭД", group="00001", mass="333.33"),
                _plan_row(101, period="2026-12-01", direction="Розница", group="00005", mass="44.44"),
                _plan_row(102, period="2026-12-01", direction="ВЭД", group="00001", mass="999.99"),
                _plan_row(200, period="2026-12-01", direction="ВЭД", group="00001", mass="500.00"),
                _plan_row(201, period="2026-12-01", direction="ВЭД", group="00001", mass="777.77"),
                _plan_row(202, period="2026-12-01", direction="ВЭД", group="00001", mass="777.77", indicator="План продаж"),
                _plan_row(203, period="2026-12-01", direction="ВЭД", group="00001", mass="700.00"),
            ]
        )
        await session.commit()

    # Входы: корректировка → перекрывающая; перенос в окне; перенос и корректировка
    # вне окна. Референс — свежайшая оперативная версия 102 (проверка свежести 019
    # требует последней успешной той же оси; вычищенность ей не помеха — вычистили
    # ПОСЛЕ записи входов). 032/П.1: пачки несут метку формирования (101, new) —
    # дефолтная пара снимка (selected 101, слепок new); scr-6 — БЕЗ метки (П.5).
    pair = (101, new_id)
    await _declare(planning_client, auth_headers, "scr-1", [_declared_row(new_id, mass_g="12.000")], formation=pair)
    b_corr = await _declare(
        planning_client, auth_headers, "scr-2", [_declared_row(new_id, mass_g="34.000")], formation=pair
    )
    b_trf = await _declare(
        planning_client,
        auth_headers,
        "scr-3",
        [_declared_row(new_id, request_period="2027-01-01", mass_g="40.000")],
        formation=pair,
    )
    await _declare(
        planning_client,
        auth_headers,
        "scr-4",
        [
            _declared_row(
                new_id,
                period="2027-05-01",
                request_period="2027-06-01",
                direction_code="ВЭД",
                analytic_group_code="00001",
                mass_g="55.000",
            )
        ],
        formation=pair,
    )
    await _declare(
        planning_client,
        auth_headers,
        "scr-5",
        [_declared_row(new_id, period="2026-08-01", request_period="2026-08-01", mass_g="66.000")],
        formation=pair,
    )
    # 032/П.5: пачка БЕЗ метки (как действующие входы приёмки 027) — не видна
    # ни в одной паре, живёт только в аудите; ключ СВОЙ (Е-ком × 00002), чтобы
    # «невидимость» не путалась с перекрытием значений чужой пачки того же ключа
    # (max(batch_id) брал бы безметочную строку и гасил scoped-ключ целиком).
    unmarked_batch = await _declare(
        planning_client,
        auth_headers,
        "scr-6",
        [
            _declared_row(
                new_id,
                direction_code="Е-ком",
                analytic_group_code="00002",
                mass_g="77.000",
            )
        ],
    )

    # 035/П.4: экранная запись версии 110 (черновик) ПОД базисом 101 — дефолт
    # селекта «Версия» («последняя сохранённая под базисом»): набор входов
    # {scr-2, scr-3} (plan_version_input) — воспроизведение по ЦЕПОЧКЕ;
    # scr-1/scr-4/scr-5 — «правки между планами» (пара жива, в набор версии не
    # входят). В списке «Базис» версии 110 НЕТ — черновики скрыты (035/П.1).
    async with planning_sessionmaker() as session:
        session.add_all(
            [
                _batch(
                    110,
                    kind="Оперативный",
                    loaded_at=datetime(2026, 11, 21, 8, 0),
                    capture_id=new_id,
                ),
                PlanVersion(
                    id=4,
                    load_batch_id=110,
                    client_ref="scr-ver-110",
                    capture_id=new_id,
                    basis_batch_id=101,
                    plan_identity="identity-110",
                    status="draft",
                    created_by="user@karatov.co",
                    created_at=datetime(2026, 11, 21, 9, 0),
                ),
                PlanVersionInput(version_id=4, declared_batch_id=b_corr),
                PlanVersionInput(version_id=4, declared_batch_id=b_trf),
            ]
        )
        await session.commit()

    return {
        "old_capture_id": old_id,
        "new_capture_id": new_id,
        "unmarked_batch": unmarked_batch,
    }


async def _get(client, headers, **params) -> dict:
    query = dict(PARAMS)
    query.update(params)
    response = await client.get(BASE, headers=headers, params=query)
    assert response.status_code == 200, response.text
    return response.json()


def _fact_index(body: dict) -> dict[tuple[str, str, str, str], str]:
    return {
        (fact["direction"], fact["analytic_group_code"], fact["period"], fact["source_code"]): fact["mass_g"]
        for fact in body["facts"]
    }


def _plan_index(body: dict, key: str) -> dict[tuple[str, str, str], str]:
    return {
        (row["direction_code"], row["analytic_group_code"], row["period"]): row["mass_g"]
        for row in body[key]
    }


async def _register_counts(sessionmaker: async_sessionmaker[AsyncSession]) -> dict[str, int]:
    async with sessionmaker() as session:
        counts = {}
        for name, model in (
            ("captures", CaptureBatch),
            ("capture_rows", CaptureRow),
            ("load_batches", LoadBatch),
            ("plan_rows", PlanOutputFact),
            ("declared_rows", DeclaredInputRow),
        ):
            counts[name] = int(
                await session.scalar(select(func.count()).select_from(model)) or 0
            )
    return counts


# --- гард и пустое состояние -------------------------------------------------


async def test_requires_authorization(planning_client) -> None:
    response = await planning_client.get(BASE, params=PARAMS)
    assert response.status_code == 401


async def test_default_start_is_current_month(planning_client, auth_headers) -> None:
    body = (await planning_client.get(BASE, headers=auth_headers)).json()
    first = date.today().replace(day=1)
    assert body["window"][0] == first.isoformat()
    assert len(body["window"]) == 4  # горизонт по умолчанию — ФД §6


async def test_start_must_be_first_day_of_month(planning_client, auth_headers) -> None:
    response = await planning_client.get(
        BASE, headers=auth_headers, params={"start": "2026-12-15"}
    )
    assert response.status_code == 422
    assert "первым днём" in response.json()["detail"]


async def test_empty_state_is_absence_not_zeros(planning_client, auth_headers) -> None:
    """Нет ни захвата, ни планов, ни входов — «нет витрины», а не нули."""
    body = await _get(planning_client, auth_headers)

    assert body["snapshot"] is None
    assert body["facts"] == []
    assert body["declared_current"] == []
    assert body["transfers"] == []
    assert body["basis_plan"] == []
    assert body["annual_plan"] == []
    assert body["basis"] == {"selected": None, "versions": [], "versions_under": []}
    assert body["annual_batches"] == []
    assert body["window"] == ["2026-12-01", "2027-01-01", "2027-02-01"]
    # Справочники живут и без данных: группы — весь словарь, металл — от имени.
    assert len(body["groups"]) == 10
    by_code = {group["code"]: group for group in body["groups"]}
    assert by_code["00006"]["metal"] == "Серебро"
    assert by_code["00010"]["metal"] == "Серебро"
    assert by_code["00001"]["metal"] == "Золото"
    assert len(body["directions"]) == 8


# --- слепок-основа и факты ---------------------------------------------------


async def test_snapshot_is_latest_accepted_summary(screen, planning_client, auth_headers) -> None:
    body = await _get(planning_client, auth_headers)
    assert body["snapshot"] == {
        "capture_id": screen["new_capture_id"],
        "as_of": NEW_AS_OF.isoformat(),
        "row_count": len(NEW_ROWS),
        "grain": GRAIN_SUMMARY,
    }


async def test_facts_pq_mapping_sources_and_window(screen, planning_client, auth_headers) -> None:
    """Маппинг каналов PQ, состав видов ФД §2, давалка и границы окна."""
    facts = _fact_index(await _get(planning_client, auth_headers))

    assert facts[("Клиенты ВЭД", "00001", "2026-12-01", "ЗаяУтв")] == "150.750"
    assert facts[("Клиенты ВЭД", "00001", "2026-12-01", "ЗаяУтвД")] == "50.250"
    assert facts[("Клиенты ВЭД", "00001", "2026-12-01", "ЗаяНеСогл")] == "10.000"
    assert facts[("Клиенты ВЭД", "00001", "2026-12-01", "Остатки")] == "7.750"
    assert facts[("Клиенты ВЭД", "00001", "2026-12-01", "ФактПлан")] == "80.000"
    assert facts[("Клиенты ВЭД", "00001", "2026-12-01", "ФактБрак")] == "5.000"
    # Давалка не вычитается из общего ЗаяУтв: обе строки видны витрине.
    assert facts[("Розница", "00006", "2027-01-01", "ЗаяУтв")] == "30.000"
    assert facts[("Розница", "00006", "2027-01-01", "ЗаяУтвД")] == "30.000"
    # Сырые каналы PQ → направления; уже-маппенное имя проходит как есть.
    assert facts[("Розница", "00005", "2027-01-01", "ЗаяУтв")] == "20.000"
    assert facts[("Клиенты Сетевики", "00002", "2027-02-01", "Остатки")] == "9.000"
    assert facts[("Клиенты ОСП", "00007", "2026-12-01", "ЗаяУтв")] == "11.000"
    assert facts[("Остатки Выст", "00003", "2026-12-01", "ФактПлан")] == "4.000"
    assert facts[("Остатки ОСП", "00003", "2026-12-01", "ФактБрак")] == "1.000"
    assert facts[("Казахстан", "00004", "2026-12-01", "ЗаяУтв")] == "6.000"
    assert facts[("Е-ком", "99001", "2026-12-01", "ЗаяУтв")] == "2.000"

    # NULL-политика и состав: вне окна и вне ФД §2 — записи нет (не ноль).
    assert ("Клиенты ВЭД", "00001", "2027-06-01", "ЗаяУтв") not in facts
    assert ("Розница", "00005", "2026-12-01", "ЗаяУтв") not in facts  # из старого слепка
    assert not any(source in {"Коррект", "ОстаткиНепр"} for *_rest, source in facts)
    assert len(facts) == 15

    # Порядок полного ключа — детерминизм ответа.
    body = await _get(planning_client, auth_headers)
    keys = [
        (fact["direction"], fact["analytic_group_code"], fact["period"], fact["source_code"])
        for fact in body["facts"]
    ]
    assert keys == sorted(keys)


async def test_horizon_and_multiple_months(screen, planning_client, auth_headers) -> None:
    """Окно режет факты: горизонт и старт управляют месяцами, которых коснулся слепок."""
    body = await _get(planning_client, auth_headers, horizon=2)
    assert body["window"] == ["2026-12-01", "2027-01-01"]
    months = {fact["period"] for fact in body["facts"]}
    assert months == {"2026-12-01", "2027-01-01"}

    body = await _get(planning_client, auth_headers, start="2027-01-01", horizon=3)
    assert body["window"] == ["2027-01-01", "2027-02-01", "2027-03-01"]
    months = {fact["period"] for fact in body["facts"]}
    assert months == {"2027-01-01", "2027-02-01"}

    response = await planning_client.get(
        BASE, headers=auth_headers, params=dict(PARAMS, horizon=13)
    )
    assert response.status_code == 422


async def test_declared_current_latest_correction_and_transfers(
    screen, planning_client, auth_headers
) -> None:
    body = await _get(planning_client, auth_headers)

    # Действующее значение ключа — последняя правка (34.000), не первая (12.000);
    # строка несёт свой batch_id (окно 027, П.5: набор входов версии/откаты).
    # 035/П.4: scoped = набор записи версии 110 (∪ пачки пары) — воспроизведение
    # от ЦЕПОЧКИ, не от пары (дефолт «Версии» — 110, последняя под базисом).
    assert body["declared_current"] == [
        {
            "batch_id": 2,
            "direction_code": "Розница",
            "analytic_group_code": "00005",
            "period": "2026-12-01",
            "mass_g": "34.000",
        }
    ]
    # Перенос — пара периодов; входы вне окна не возвращаются.
    assert body["transfers"] == [
        {
            "batch_id": 3,
            "direction_code": "Розница",
            "analytic_group_code": "00005",
            "period": "2026-12-01",
            "request_period": "2027-01-01",
            "mass_g": "40.000",
        }
    ]

    # Перенос, чей приходящий месяц в окне, а исходящий вне — возвращается.
    body = await _get(planning_client, auth_headers, start="2027-06-01", horizon=2)
    transfers = {(row["period"], row["request_period"]) for row in body["transfers"]}
    assert ("2027-05-01", "2027-06-01") in transfers


async def test_direct_dml_row_without_group_is_excluded(
    screen, planning_client, auth_headers, planning_sessionmaker
) -> None:
    """Фильтр «группа ≠ null» — защита от прямого DML: приём группу требует всегда."""
    async with planning_sessionmaker() as session:
        session.add(
            CaptureRow(
                capture_id=screen["new_capture_id"],
                row_no=900,
                grain=GRAIN_SUMMARY,
                period=date(2026, 12, 1),
                channel="ВЭД",
                analytic_group_code=None,
                analytic_group_name=None,
                source_code="ЗаяУтв",
                contract_type_d=False,
                use_flag=True,
                qty_pcs=Decimal("1.000"),
                mass_g=Decimal("500.000"),
            )
        )
        await session.commit()

    facts = _fact_index(await _get(planning_client, auth_headers))
    assert facts[("Клиенты ВЭД", "00001", "2026-12-01", "ЗаяУтв")] == "150.750"


# --- базис и годовой ---------------------------------------------------------


async def test_basis_versions_and_default_selection(screen, planning_client, auth_headers) -> None:
    body = await _get(planning_client, auth_headers)

    version_ids = [item["load_batch_id"] for item in body["basis"]["versions"]]
    assert version_ids == [101, 100]  # от свежей к старым; вычищенная 102 не предлагается
    assert body["basis"]["selected"]["load_batch_id"] == 101
    assert body["basis"]["selected"]["capture_id"] == screen["new_capture_id"]
    assert body["basis"]["selected"]["param_plan_kind"] == "Оперативный"

    # 034/П.2: файловые версии заголовка не имеют — эталон NULL. 035/П.4: под
    # файловым 101 — экранная версия 110 фикстуры (черновик, дефолт селекта
    # «Версия»; в списке «Базис» её нет — черновики скрыты, 035/П.1).
    assert all(item["basis_batch_id"] is None for item in body["basis"]["versions"])
    assert [item["load_batch_id"] for item in body["basis"]["versions_under"]] == [110]

    # План базиса: NULL-масса не операнд («План оборачиваемости»-строка), 2 знака.
    plans = _plan_index(body, "basis_plan")
    assert plans == {
        ("ВЭД", "00001", "2026-12-01"): "222.22",
        ("ВЭД", "00001", "2027-01-01"): "333.33",
        ("Розница", "00005", "2026-12-01"): "44.44",
    }


async def test_explicit_basis_batch_selects_older_version(screen, planning_client, auth_headers) -> None:
    body = await _get(planning_client, auth_headers, basis_batch_id=100)
    assert body["basis"]["selected"]["load_batch_id"] == 100
    assert _plan_index(body, "basis_plan") == {
        ("ВЭД", "00001", "2026-12-01"): "111.11",
        ("ВЭД", "00001", "2027-01-01"): "55.55",
    }


async def test_default_basis_prefers_latest_agreed(
    screen, planning_client, auth_headers, planning_sessionmaker
) -> None:
    """034/П.1: дефолт эталона — последний СОГЛАСОВАННЫЙ, не свежая версия:
    сравнивают с утверждённым прошлым; свежие черновики соседей (кейс живой
    проверки 15.12: v27 поверх согласованного v26) дефолт не сдвигают.
    Согласованных нет — прежнее поведение (свежая версия)."""
    # 103 — свежий ЧЕРНОВИК поверх 101 (старше нет согласованных — дефолт 103?).
    async with planning_sessionmaker() as session:
        session.add_all(
            [
                _batch(
                    103,
                    kind="Оперативный",
                    loaded_at=datetime(2026, 11, 27, 8, 0),
                    capture_id=screen["new_capture_id"],
                ),
                PlanVersion(
                    id=2,
                    load_batch_id=103,
                    client_ref="scr-draft-103",
                    capture_id=screen["new_capture_id"],
                    basis_batch_id=101,
                    parent_batch_id=101,
                    plan_identity="identity-103",
                    status="draft",
                    created_by="user@karatov.co",
                    created_at=datetime(2026, 11, 27, 9, 0),
                ),
                PlanVersion(
                    id=3,
                    load_batch_id=101,
                    client_ref="scr-agreed-101",
                    capture_id=screen["new_capture_id"],
                    basis_batch_id=100,
                    parent_batch_id=100,
                    plan_identity="identity-101",
                    status="agreed",
                    created_by="user@karatov.co",
                    created_at=datetime(2026, 11, 20, 9, 0),
                ),
            ]
        )
        await session.commit()

    body = await _get(planning_client, auth_headers)
    # Свежий черновик 103 не сдвинул дефолт: эталон — согласованный 101.
    assert body["basis"]["selected"]["load_batch_id"] == 101
    # Рабочие версии под согласованным эталоном 101 — черновики 103 и 110
    # (свежие сверху; 110 — экранная версия фикстуры). 035/П.1: сами черновики
    # в списке «Базис» не показываются; согласованных нет — дефолт был бы
    # последний ФАЙЛОВЫЙ (не «свежая версия», как в 034).
    assert [item["load_batch_id"] for item in body["basis"]["versions_under"]] == [
        103,
        110,
    ]

async def test_default_basis_agreed_outside_top5(
    screen, planning_client, auth_headers, planning_sessionmaker
) -> None:
    """035/П.1 (живой дефект 8 волны 035): дефолт — последний согласованный
    ВСЕГО списка, НЕ в пределах топ-5 выдачи. Шесть файловых свежее
    согласованного: дефолт находится, запись ДОПИСЫВАЕТСЯ в выдачу селекта
    (топ-5 + дефолт) — эталон всегда выбираем, дефолт не «теряется» при
    переоткрытии."""
    async with planning_sessionmaker() as session:
        session.add_all(
            [
                _batch(
                    130 + i,
                    kind="Оперативный",
                    loaded_at=datetime(2026, 11, 30, 8, 0, i),
                    capture_id=screen["new_capture_id"],
                )
                for i in range(6)
            ]
        )
        session.add_all(
            [
                _batch(
                    120,
                    kind="Оперативный",
                    loaded_at=datetime(2026, 11, 10, 8, 0),
                    capture_id=screen["new_capture_id"],
                ),
                PlanVersion(
                    id=6,
                    load_batch_id=120,
                    client_ref="scr-ag-120",
                    capture_id=screen["new_capture_id"],
                    basis_batch_id=100,
                    plan_identity="identity-120",
                    status="agreed",
                    created_by="user@karatov.co",
                    created_at=datetime(2026, 11, 10, 9, 0),
                ),
            ]
        )
        await session.commit()

    body = await _get(planning_client, auth_headers)
    # Дефолт — согласованный 120, хотя топ-5 выдачи — свежие файловые 130-135.
    assert body["basis"]["selected"]["load_batch_id"] == 120
    listed = [item["load_batch_id"] for item in body["basis"]["versions"]]
    assert listed == [135, 134, 133, 132, 131, 120]
    # Дефолт дописан ПОСЛЕ топ-5 — эталон виден в селекте (снимает дефект 8).


async def test_approve_makes_version_basis_and_default(
    screen, planning_client, auth_headers
) -> None:
    """035/П.1: «Согласовать» → версия становится эталоном: появляется в
    списке «Базис», дефолт переезжает на неё (свежесть списков после
    approve). До согласования черновик в списке не показывается."""
    before = await _get(planning_client, auth_headers)
    assert 110 not in [v["load_batch_id"] for v in before["basis"]["versions"]]
    assert before["basis"]["selected"]["load_batch_id"] == 101  # файловый

    approve = await planning_client.post(
        "/api/v1/fin-plan/planning/versions/4/approve", headers=auth_headers
    )
    assert approve.status_code == 200, approve.text

    after = await _get(planning_client, auth_headers)
    listed = [v["load_batch_id"] for v in after["basis"]["versions"]]
    assert listed == [110, 101, 100]  # согласованный 110 — свежий эталон
    assert after["basis"]["selected"]["load_batch_id"] == 110  # дефолт переехал



async def test_explicit_purged_basis_keeps_metadata_but_no_rows(
    screen, planning_client, auth_headers
) -> None:
    """Вычищенная версия: селект допустим, строки не отдаются («—», не 0)."""
    body = await _get(planning_client, auth_headers, basis_batch_id=102)
    assert body["basis"]["selected"]["load_batch_id"] == 102
    assert body["basis_plan"] == []


async def test_basis_validation(screen, planning_client, auth_headers) -> None:
    missing = await planning_client.get(
        BASE, headers=auth_headers, params=dict(PARAMS, basis_batch_id=999)
    )
    assert missing.status_code == 422
    assert "не найдена" in missing.json()["detail"]

    wrong_kind = await planning_client.get(
        BASE, headers=auth_headers, params=dict(PARAMS, basis_batch_id=203)
    )
    assert wrong_kind.status_code == 422
    assert "базис обязан быть планом" in wrong_kind.json()["detail"]


async def test_annual_batch_is_latest_with_indicator(screen, planning_client, auth_headers) -> None:
    """Годовой — последняя версия, НЕСУЩАЯ «План выпуска»: 202 без строк показателя
    и 201 вычищенная пропускаются, хотя они свежее 203."""
    body = await _get(planning_client, auth_headers)
    # 031/П.2: ответ — список батчей ПО ГОДАМ окна; окно дек-26…фев-27 несёт
    # год 2027 (годовых года 2026 в фикстуре нет), годовой — 203.
    assert [b["load_batch_id"] for b in body["annual_batches"]] == [203]
    assert _plan_index(body, "annual_plan") == {("ВЭД", "00001", "2026-12-01"): "700.00"}


async def test_annual_batches_follow_year_of_each_month(
    screen, planning_client, auth_headers, planning_sessionmaker
) -> None:
    """031/П.2: годовой подбирается ПО ГОДУ МЕСЯЦА окна — не «один latest на всё
    окно» (дефект 08.12: переходящее окно ноя-26…фев-27 получало годовой-2027
    latest-подбором единым на окно, и 2026-месяцы годовой теряли).

    Фикстура: все годовые — param_year=2027 (батч 203). Добавляем годовой-2026
    (батч 210): окно дек-26…фев-27 обязано нести ОБА — 2026-месяцам годовой-2026,
    2027-месяцам годовой-2027; год без своего годового не эмулируется чужим."""
    async with planning_sessionmaker() as session:
        session.add_all(
            [
                _batch(210, kind="Годовой", loaded_at=datetime(2026, 11, 1, 8, 0), capture_id=None, year=2026),
                _plan_row(210, period="2026-12-01", direction="ВЭД", group="00002", mass="111.00"),
            ]
        )
        await session.commit()

    body = await _get(planning_client, auth_headers)
    assert [b["load_batch_id"] for b in body["annual_batches"]] == [210, 203]
    assert _plan_index(body, "annual_plan") == {
        ("ВЭД", "00002", "2026-12-01"): "111.00",  # годовой-2026, месяц года 2026
        ("ВЭД", "00001", "2026-12-01"): "700.00",  # годовой-2027 (янв/фев-27 в окне)
    }

    # Окно ЧИСТО 2026-месяцев: батч 203 (год 2027) из подбора исчезает.
    only_2026 = await _get(planning_client, auth_headers, start="2026-11-01", horizon=2)
    assert [b["load_batch_id"] for b in only_2026["annual_batches"]] == [210]


# --- справочники, детерминизм, read-only -------------------------------------


async def test_groups_reference_covers_dictionary_and_unknown_codes(
    screen, planning_client, auth_headers
) -> None:
    body = await _get(planning_client, auth_headers)
    groups = {group["code"]: group for group in body["groups"]}

    assert set(groups) == {f"{i:05d}" for i in range(1, 11)} | {"99001"}
    # Неизвестный словарю код получил имя из слепка (замороженное при захвате).
    assert groups["99001"]["name"] == "Новая группа без словаря"
    assert groups["99001"]["metal"] == "Золото"
    assert groups["00007"]["metal"] == "Серебро"
    # Живое имя словаря приоритетнее замороженного имени слепка.
    assert groups["00005"]["name"] == "Цепи"
    codes = [group["code"] for group in body["groups"]]
    assert codes == sorted(codes)


async def test_repeated_request_is_identical(screen, planning_client, auth_headers) -> None:
    first = await _get(planning_client, auth_headers)
    second = await _get(planning_client, auth_headers)
    assert first == second

    other = await _get(planning_client, auth_headers, basis_batch_id=100)
    again = await _get(planning_client, auth_headers, basis_batch_id=100)
    assert other == again


async def test_get_is_read_only(
    screen, planning_client, auth_headers, planning_sessionmaker
) -> None:
    before = await _register_counts(planning_sessionmaker)
    await _get(planning_client, auth_headers)
    await _get(planning_client, auth_headers, basis_batch_id=100)
    await _get(planning_client, auth_headers, horizon=1)
    after = await _register_counts(planning_sessionmaker)
    assert before == after


# --- 032/П.2/П.3/П.5: scoped-выдача входов формирования --------------------------------------

async def test_scoped_inputs_follow_version_not_pair(
    screen, planning_client, auth_headers
) -> None:
    """035/П.3+П.4: воспроизведение входов — от ВЕРСИИ (цепочка), не от пары.

    Дефолт (базис 101 → «Версия» 110, последняя под ним; явный
    version_batch_id — тот же набор): входы = набор записи версии ∪ пачки
    пары (101, new) — 34.000/40.000 на месте. Смена СЛЕПКА входы НЕ гасит
    (набор версии не привязан к слепку — строгость v8 снята, витрина
    пересчитывается от свежего факта, правки живут цепочкой). «— новая»
    (version_is_new) — чистый лист: пусто. Базис без версий (100, файловый) —
    «— новая» по дефолт-правилу: пусто. П.5: пачка БЕЗ метки не видна нигде
    (ключ свой — не перекрытие, а scoped-фильтр)."""
    # Дефолт: selected 101, «Версия» — 110 (последняя под базисом): входы на месте.
    body = await _get(planning_client, auth_headers)
    assert [row["mass_g"] for row in body["declared_current"]] == ["34.000"]
    assert [row["mass_g"] for row in body["transfers"]] == ["40.000"]

    # Явный селект «Версии» (version_batch_id=110) — тот же набор: параметр
    # определяет запись цепочки, чьи входы воспроизводятся.
    explicit = await _get(planning_client, auth_headers, version_batch_id=110)
    assert [row["mass_g"] for row in explicit["declared_current"]] == ["34.000"]
    assert [row["mass_g"] for row in explicit["transfers"]] == ["40.000"]

    # Смена слепка НЕ гасит входы: набор версии 110 воспроизводится и на
    # старом слепке (срез факта другой, цепочка правок — та же).
    other_capture = await _get(
        planning_client, auth_headers, capture_id=screen["old_capture_id"]
    )
    assert [row["mass_g"] for row in other_capture["declared_current"]] == ["34.000"]
    assert [row["mass_g"] for row in other_capture["transfers"]] == ["40.000"]

    # «— новая» — чистый лист: набор версии не воспроизводится, пачек пары нет.
    new_plan = await _get(planning_client, auth_headers, version_is_new=True)
    assert new_plan["declared_current"] == []
    assert new_plan["transfers"] == []

    # Базис без версий (100, файловый) — «— новая» по дефолт-правилу: пусто.
    no_versions = await _get(planning_client, auth_headers, basis_batch_id=100)
    assert no_versions["declared_current"] == []
    assert no_versions["transfers"] == []

    # Возврат к дефолту — воспроизводимость цепочки.
    back = await _get(planning_client, auth_headers)
    assert [row["mass_g"] for row in back["declared_current"]] == ["34.000"]
    assert [row["mass_g"] for row in back["transfers"]] == ["40.000"]


async def test_unmarked_declared_nowhere_in_screen_only_audit(
    screen, planning_client, auth_headers
) -> None:
    """032/П.5: пачки БЕЗ метки (действующие входы приёмки 027) — не показываются
    НИГДЕ в снимке (ни в одной паре), но доступны в аудите: /batches несёт метку
    NULL, /audit отдаёт строки."""
    for params in (
        {},  # пара по умолчанию (101, new)
        {"basis_batch_id": 100},
        {"capture_id": screen["old_capture_id"]},
    ):
        body = await _get(planning_client, auth_headers, **params)
        keys = {
            (row["direction_code"], row["analytic_group_code"], row["period"])
            for row in body["declared_current"] + body["transfers"]
        }
        assert ("Е-ком", "00002", "2026-12-01") not in keys, params

    batches = await planning_client.get(
        "/api/v1/fin-plan/declared-inputs/batches", headers=auth_headers, params={"limit": 50}
    )
    unmarked = next(
        item for item in batches.json()["items"] if item["client_ref"] == "scr-6"
    )
    assert unmarked["basis_batch_id"] is None and unmarked["capture_id"] is None
    assert unmarked["row_count"] == 1

    audit = await planning_client.get(
        "/api/v1/fin-plan/declared-inputs/audit",
        headers=auth_headers,
        params={"direction_code": "Е-ком", "limit": 10},
    )
    assert audit.status_code == 200
    assert [item["new_mass_g"] for item in audit.json()["items"]] == ["77.000"]


async def test_unsaved_formations_list_unfixed_pairs(
    screen, planning_client, auth_headers
) -> None:
    """032/П.3: unsaved_formations — пары пачек с меткой, не вошедших ни в один
    набор версий («правки между планами»). Пачки без метки в индикатор не
    попадают (пары нет); зафиксированные версией — исчезнут
    (test_version_basis_carries_its_recorded_inputs)."""
    body = await _get(planning_client, auth_headers)
    assert body["unsaved_formations"] == [
        {"basis_batch_id": 101, "capture_id": screen["new_capture_id"]}
    ]


async def test_foreign_fresh_row_does_not_quash_scoped_key(
    screen, planning_client, auth_headers, planning_sessionmaker
) -> None:
    """032/П.2 (review кр.1) → 035/П.4, новая постановка: «последняя» — в
    ПРЕДЕЛАХ набора выбранной версии (∪ пачки её пары).

    Две версии с общим ключом: версия 111 (базис 100) несёт более свежую
    строку того же ключа (99.000, batch_id выше пачек версии 110) — она НЕ
    гасит ключ scoped-выдачи версии 110 (базис 101): фильтр пачек стоит
    внутри подзапроса `latest` (до group_by). Дефект кр.1: глобальный
    max(batch_id) брал чужую строку, scoped-фильтр внешнего запроса её
    отбрасывал — и ключ (Розница × 00005 × 2026-12) исчезал из выдачи
    формирования целиком, правка (34.000) пропадала при возврате."""
    # Чужая версия: базис 100, запись 111 (черновик); её пачка — тот же ключ,
    # более свежая строка (batch_id выше пачек версии 110), значение 99.000.
    await _declare(
        planning_client,
        auth_headers,
        "scr-7",
        [_declared_row(screen["new_capture_id"], mass_g="99.000")],
        formation=(100, screen["new_capture_id"]),
    )
    async with planning_sessionmaker() as session:
        recorded = set(
            (
                await session.execute(
                    select(DeclaredInputBatch.id).where(
                        DeclaredInputBatch.client_ref == "scr-7"
                    )
                )
            ).scalars()
        )
        session.add_all(
            [
                _batch(
                    111,
                    kind="Оперативный",
                    loaded_at=datetime(2026, 11, 22, 8, 0),
                    capture_id=screen["new_capture_id"],
                ),
                PlanVersion(
                    id=5,
                    load_batch_id=111,
                    client_ref="scr-ver-111",
                    capture_id=screen["new_capture_id"],
                    basis_batch_id=100,
                    plan_identity="identity-111",
                    status="draft",
                    created_by="user@karatov.co",
                    created_at=datetime(2026, 11, 22, 9, 0),
                ),
                *(
                    PlanVersionInput(version_id=5, declared_batch_id=batch_id)
                    for batch_id in sorted(recorded)
                ),
            ]
        )
        await session.commit()

    # Своя версия (110, базис 101): правка на месте — чужая свежая строка
    # версии 111 её не гасит.
    body = await _get(planning_client, auth_headers)
    assert [row["mass_g"] for row in body["declared_current"]] == ["34.000"]
    assert [row["mass_g"] for row in body["transfers"]] == ["40.000"]

    # Чужая версия (111, базис 100): видит СВОЁ свежее значение, не «пусто»
    # (и по дефолт-правилу — 111 последняя под базисом 100).
    other = await _get(
        planning_client, auth_headers, basis_batch_id=100, version_batch_id=111
    )
    assert [row["mass_g"] for row in other["declared_current"]] == ["99.000"]
    assert other["transfers"] == []
    default_under = await _get(planning_client, auth_headers, basis_batch_id=100)
    assert [row["mass_g"] for row in default_under["declared_current"]] == ["99.000"]

    # Возврат к своей версии — воспроизводимость (правка не потерялась).
    back = await _get(planning_client, auth_headers)
    assert [row["mass_g"] for row in back["declared_current"]] == ["34.000"]


async def test_version_basis_carries_its_recorded_inputs(
    screen, planning_client, auth_headers, planning_sessionmaker
) -> None:
    """032/П.2 (verify кр.1, must_fix; зона риска брифа): корректировка плана №X —
    входы = НАБОР ЗАПИСИ версии X (plan_version_input) ∪ пачки той же пары
    (базис X × слепок); свежая правка пары перекрывает запись версии
    (max(batch_id) внутри объединения). Смена слепка — набор версии не
    тянется за батчем базиса (пара, не батч); запись версии гасит
    unsaved_formations (индикатор «правки между планами»)."""
    new_id = screen["new_capture_id"]

    # Правки пары (100 × new), которую запишет версия: два разных ключа —
    # обе строки действующие (как их собирает экран: батчи видимых строк).
    await _declare(
        planning_client,
        auth_headers,
        "scr-8",
        [_declared_row(new_id, mass_g="11.000")],
        formation=(100, new_id),
    )
    await _declare(
        planning_client,
        auth_headers,
        "scr-9",
        [
            _declared_row(
                new_id,
                direction_code="ВЭД",
                analytic_group_code="00001",
                mass_g="22.000",
            )
        ],
        formation=(100, new_id),
    )

    # Пара ещё не в версии — индикатор несёт её.
    body = await _get(planning_client, auth_headers)
    assert {"basis_batch_id": 100, "capture_id": new_id} in body["unsaved_formations"]

    # «Сохранить»: экранная запись версии — батч 300, набор входов = пачки
    # действующих строк пары (канон записи: scr-8, scr-9).
    async with planning_sessionmaker() as session:
        recorded = set(
            (
                await session.execute(
                    select(DeclaredInputBatch.id).where(
                        DeclaredInputBatch.client_ref.in_(["scr-8", "scr-9"])
                    )
                )
            ).scalars()
        )
        session.add_all(
            [
                _batch(
                    300,
                    kind="Оперативный",
                    loaded_at=datetime(2026, 11, 28, 8, 0),
                    capture_id=new_id,
                ),
                PlanVersion(
                    id=1,
                    load_batch_id=300,
                    client_ref="scr-ver",
                    capture_id=new_id,
                    basis_batch_id=100,
                    plan_identity="identity-300",
                    status="draft",
                    created_by="user@karatov.co",
                    created_at=datetime(2026, 11, 28, 9, 0),
                ),
                *(
                    PlanVersionInput(version_id=1, declared_batch_id=batch_id)
                    for batch_id in sorted(recorded)
                ),
            ]
        )
        await session.commit()

    # 035/П.1: дефолт эталона — НЕ черновик: selected — файловый 101 (последний
    # файловый, согласованных нет), список «Базис» несёт только файловые.
    body = await _get(planning_client, auth_headers)
    assert body["basis"]["selected"]["load_batch_id"] == 101
    assert [item["load_batch_id"] for item in body["basis"]["versions"]] == [101, 100]

    # Корректировка под базисом 100 («Версия» — 300, последняя под ним):
    # набор записи версии ВОСПРОИЗВОДИТСЯ — входы видны ещё до правок пары.
    body = await _get(planning_client, auth_headers, basis_batch_id=100)
    assert sorted(row["mass_g"] for row in body["declared_current"]) == [
        "11.000",
        "22.000",
    ]
    # 034/П.2 → 035: экранные версии несут эталон — версия 300 «под базисом 100»
    # (список «Версии» при ЭТАЛОНЕ 100); дефолт-эталон 101 — под ним версия 110
    # фикстуры (свёртка «рабочих версий под базисом»).
    body = await _get(planning_client, auth_headers)
    assert [item["load_batch_id"] for item in body["basis"]["versions_under"]] == [110]
    body = await _get(planning_client, auth_headers, basis_batch_id=100)
    under = body["basis"]["versions_under"]
    assert [item["load_batch_id"] for item in under] == [300]
    assert under[0]["basis_batch_id"] == 100
    assert under[0]["plan_status"] == "draft"
    # 035/П.1: в списке «Базис» черновика 300 нет (скрыт) — эталон 300
    # появится только после согласования; сейчас он только «Версия» под 100.
    # Запись версии зафиксировала пачки пары — индикатор пары (100, new) погас.
    assert {"basis_batch_id": 100, "capture_id": new_id} not in (
        body["unsaved_formations"]
    )

    # Правка той же пары (100 × new), ключ scr-8, свежее записи версии:
    # 55.000 перекрывает 11.000 (max(batch_id) внутри объединения набора
    # версии и пачек пары) — «входы последней версии X + текущие черновики».
    # load_batch строки — 300: свежесть 019 требует последнюю успешную оси
    # (2027, Оперативный) — батч 300, вставленный выше, свежее 102.
    await _declare(
        planning_client,
        auth_headers,
        "scr-10",
        [_declared_row(new_id, mass_g="55.000", load_batch_id=300)],
        formation=(100, new_id),
    )
    body = await _get(planning_client, auth_headers, basis_batch_id=100)
    assert sorted(row["mass_g"] for row in body["declared_current"]) == [
        "22.000",
        "55.000",
    ]
    assert {"basis_batch_id": 100, "capture_id": new_id} in body["unsaved_formations"]

    # Смена слепка: пара (300 × old) пуста, набор версии (300 × new) не
    # тянется за батчем базиса — чистый старт (входы принадлежат паре).
    other_capture = await _get(
        planning_client,
        auth_headers,
        basis_batch_id=300,
        capture_id=screen["old_capture_id"],
    )
    assert other_capture["declared_current"] == []
    assert other_capture["transfers"] == []

"""Миграция 0017 — приём зерна `sales` (F20, окно 029).

Канон `test_migration_0011_capture_balances.py` / `test_migration_0012_capture_balances_
wh_type.py`: прогон `upgrade → downgrade → upgrade` на непустых таблицах (принцип V),
форма строк ВСЕХ ЧЕТЫРЁХ зерён по расширенному CHECK (принять корректные, отвергнуть
битые — включая регресс ветвей `summary`/`detail`/`balances` и инвариант аддитивности
«новые колонки NULL у чужих строк»), отказ отката ДО изменения схемы при живых данных
sales (принцип III), компиляция новых DDL/текста CHECK под целевой диалект (SQLite его
не воспроизводит, `docs/pitfalls.md`) и сведение литералов: models ↔ 0017 ↔ прежняя
ревизия (грабля F8.3). Сверка «models == литерал ГОЛОВНОЙ ревизии» переехала сюда из
`test_migration_0012_*.py` (F20): владелец инварианта — головная ревизия, тест, пиннящий
модели на 0012, краснел бы от каждой следующей замены CHECK (грабля «схема миграции vs
модели ЦЕЛИКОМ», pitfalls).
"""
from __future__ import annotations

import importlib.util
from datetime import date
from pathlib import Path
from types import ModuleType

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from sqlalchemy import CheckConstraint, create_engine, inspect, text
from sqlalchemy.dialects import mssql
from sqlalchemy.exc import IntegrityError

from db.models import CaptureRow

REPO_ROOT = Path(__file__).resolve().parents[1]
VERSIONS_DIR = REPO_ROOT / "migrations" / "versions"


def _load(filename: str) -> ModuleType:
    path = VERSIONS_DIR / filename
    spec = importlib.util.spec_from_file_location(path.stem, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MIGRATION_0012 = _load("0012_capture_balances_wh_type.py")
MIGRATION_0016 = _load("0016_plan_version.py")
MIGRATION_0017 = _load("0017_capture_sales.py")

TARGET = MIGRATION_0017.revision
PREVIOUS = MIGRATION_0016.revision
CHECK_CONSTRAINT_NAME = "ck_capture_row_grain_matches_references"

#: Новые колонки `capture_row` (F20, П.4).
NEW_ROW_COLUMNS = ("contractor_ref", "dept_group", "cost_rub")
#: Сентинел пустой ссылки — 16 нулевых байт (конвенция 1С, прецедент balances-блока).
SENTINEL = bytes(16).hex()
#: Настоящая ссылка контрагента — любая не-нулевая (для продаж с известным покупателем).
CONTRACTOR_REF = "c1" * 16

#: Прогон на журнале (сценарий guard-отката по `sales_limit`). `started_at` задаётся
#: ЯВНО: дефолт `(SYSDATETIME())` на SQLite — неизвестная функция (грабля F2,
#: канон `test_migration_0014._insert_run`).
_RUN_INSERT_WITH_SALES_LIMIT = (
    "INSERT INTO capture_purge_run (operation, mode, started_at, requested_by, chunk_rows,"
    " sales_limit) VALUES ('retention', 'real', '2026-12-02 06:00:00', 'user@karatov.co',"
    " 5000, 4)"
)


@pytest.fixture
def migrated_db(tmp_path, monkeypatch):
    db_path = tmp_path / "capture_sales_migration.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path.as_posix()}")
    config = Config(str(REPO_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    engine = create_engine(f"sqlite:///{db_path.as_posix()}")
    yield config, engine
    engine.dispose()


# --- фикстура: БД на ревизии 0016 с версиями трёх прежних зерён ---------------------------


def _insert_batch(connection, capture_id: int, grain: str, *, as_of: str) -> None:
    connection.execute(
        text(
            "INSERT INTO capture_batch (capture_id, as_of, grain, fingerprint, row_count,"
            " checksum_qty_pcs, checksum_mass_g, status, loaded_at, loaded_by) VALUES"
            " (:capture_id, :as_of, :grain, :fingerprint, 3, '3.000', '7.500',"
            " 'accepted', :as_of, 'finplan-job@karatov.co')"
        ),
        {
            "capture_id": capture_id,
            "as_of": as_of,
            "grain": grain,
            "fingerprint": f"{capture_id:064x}",
        },
    )


def _row_values(capture_id: int, row_no: int, grain: str, **overrides) -> dict:
    values = {
        "capture_id": capture_id,
        "row_no": row_no,
        "grain": grain,
        "period": date(2026, 11, 12).isoformat(),
        "channel": "Розница",
        "analytic_group_code": "00001",
        "analytic_group_name": "Бриллианты",
        "source_code": "ФактПлан",
        "contract_type_d": 0,
        "use_flag": 1,
        "qty_pcs": "1.000",
        "mass_g": "2.500",
        "request_ref": None,
        "request_name": None,
        "plan_ref": None,
        "plan_name": None,
        "cw_ref": None,
        "cw_name": None,
        "nomenclature_ref": None,
        "plan_type_name": None,
        "series_ref": None,
        "warehouse_ref": None,
        "warehouse_rest_ref": None,
        "wh_type": None,
        "wh_type_rest": None,
    }
    if grain == "detail":
        empty = bytes(16)
        values.update(
            request_ref=empty,
            request_name="",
            plan_ref=empty,
            plan_name="",
            cw_ref=empty,
            cw_name="",
            nomenclature_ref=empty,
            plan_type_name="",
        )
    values.update(overrides)
    return values


def _balances_values(capture_id: int, row_no: int, **overrides) -> dict:
    """Корректная форма balances: измерения NULL, ссылки заполнены, wh_type — по вызову."""
    values = _row_values(capture_id, row_no, "balances")
    values.update(
        {
            "channel": None,
            "analytic_group_code": None,
            "analytic_group_name": None,
            "source_code": "Пути",
            "mass_fine_g": None,
            "nomenclature_ref": SENTINEL,
            "series_ref": SENTINEL,
            "warehouse_ref": SENTINEL,
            "warehouse_rest_ref": SENTINEL,
            "wh_type": "Розничное подразделение",
            "wh_type_rest": None,
        }
    )
    values.update(overrides)
    return values


def _sales_values(capture_id: int, row_no: int, **overrides) -> dict:
    """Корректная форма sales (ветвь 0017): собственные ссылки зерна заполнены,
    `contractor_ref` — значение (сентинел допускается), `dept_group`/`cost_rub` —
    NULL допустимы (NULL-семантика источника), `mass_fine_g` — wire-NULL (вариант (а))."""
    values = _row_values(capture_id, row_no, "sales")
    values.update(
        {
            "source_code": "Продажи",
            "period": date(2026, 11, 1).isoformat(),
            "mass_fine_g": None,
            "nomenclature_ref": SENTINEL,
            "series_ref": SENTINEL,
            "contractor_ref": CONTRACTOR_REF,
            "dept_group": None,
            "cost_rub": None,
        }
    )
    values.update(overrides)
    return values


def _insert_one(connection, values: dict, *, drop: tuple[str, ...] = ()) -> None:
    """`drop` — колонки, которых на ЭТОЙ ревизии ещё нет (канон 0011
    `include_new_columns`): вставка «до upgrade» не знает новых колонок."""
    columns = [c for c in values if c not in drop]
    placeholders = ", ".join(f":{c}" for c in columns)
    connection.execute(
        text(f"INSERT INTO capture_row ({', '.join(columns)}) VALUES ({placeholders})"),
        {c: values[c] for c in columns},
    )


def _seed_at_0016(engine, config) -> None:
    """Три версии (summary/detail/balances) на ревизии 0016 — непустые таблицы
    (принцип V) и база для up-down-up без guard-отказа."""
    command.upgrade(config, PREVIOUS)
    with engine.begin() as connection:
        _insert_batch(connection, 1, "summary", as_of="2026-08-19 08:57:38.000000")
        _insert_one(connection, _row_values(1, 1, "summary"))
        _insert_batch(connection, 2, "detail", as_of="2026-08-25 08:59:55.000000")
        _insert_one(connection, _row_values(2, 1, "detail"))
        _insert_batch(connection, 3, "balances", as_of="2026-11-12 06:01:17.000000")
        _insert_one(connection, _balances_values(3, 1))


def _add_sales_batch(connection) -> None:
    """Версия sales (capture_id=4): строки зерна ссылаются на батч СВОЕГО зерна
    (составной FK `fk_capture_row_batch_grain`, F8.3)."""
    _insert_batch(connection, 4, "sales", as_of="2026-12-02 06:10:00.000000")


def _columns(engine, table: str) -> dict:
    return {c["name"]: c for c in inspect(engine).get_columns(table)}


# --- цепочка и длина идентификатора --------------------------------------------------------


def test_0017_follows_0016() -> None:
    assert MIGRATION_0017.down_revision == MIGRATION_0016.revision


def test_revision_id_fits_alembic_version_column() -> None:
    """Граница 32 — фактическая длина боевой `alembic_version.version_num` VARCHAR(32)
    на MS SQL (грабля деплой-отказа 18.11, канон `test_migration_0014_*:205-227`).
    Здесь — точечная проверка новой ревизии; класс по всем файлам ловит тест 0014."""
    assert len(MIGRATION_0017.revision) <= 32


# --- upgrade: структура ---------------------------------------------------------------------


def test_upgrade_adds_nullable_columns_without_backfill(migrated_db) -> None:
    config, engine = migrated_db
    _seed_at_0016(engine, config)

    command.upgrade(config, TARGET)

    row_columns = _columns(engine, "capture_row")
    for column in NEW_ROW_COLUMNS:
        assert column in row_columns, f"колонка {column} отсутствует после upgrade"
        assert row_columns[column]["nullable"], f"колонка {column} обязана быть nullable"

    batch_columns = _columns(engine, "capture_batch")
    assert "checksum_cost_rub" in batch_columns
    assert batch_columns["checksum_cost_rub"]["nullable"], "NULL = мера не заявлена, не ноль"

    run_columns = _columns(engine, "capture_purge_run")
    assert "sales_limit" in run_columns
    assert run_columns["sales_limit"]["nullable"], "NULL у прогонов до F20 — правило не фиксировалось"

    # Бэкфилла нет: NULL у всех существующих строк (законное «колонок не существовало»).
    with engine.connect() as connection:
        values = connection.execute(
            text("SELECT contractor_ref, dept_group, cost_rub FROM capture_row")
        ).all()
    assert values == [(None, None, None)] * 3
    with engine.connect() as connection:
        checksum = connection.execute(
            text("SELECT checksum_cost_rub FROM capture_batch")
        ).scalars().all()
    assert checksum == [None] * 3


# --- форма строк по расширенному CHECK ------------------------------------------------------


def test_sales_grain_rejected_before_accepted_after(migrated_db) -> None:
    """Четвёртая ветвь ровно новая: на 0016 строка sales отвергается CHECK-инвариантом
    (не совпадает ни с одной ветвью), на 0017 — принимается."""
    config, engine = migrated_db
    _seed_at_0016(engine, config)
    with engine.begin() as connection:
        _add_sales_batch(connection)

    # До upgrade новых колонок нет вовсе — вставка без них; частица зерна одна.
    with pytest.raises(IntegrityError), engine.begin() as connection:
        _insert_one(connection, _sales_values(4, 1), drop=NEW_ROW_COLUMNS)

    command.upgrade(config, TARGET)

    with engine.begin() as connection:
        _insert_one(connection, _sales_values(4, 1))
        sales = connection.execute(
            text("SELECT COUNT(*) FROM capture_row WHERE grain = 'sales'")
        ).scalar_one()
    assert sales == 1


def test_check_accepts_well_formed_rows_of_all_four_grains(migrated_db) -> None:
    """Корректные формы sales проходят во всех разрешённых вариациях: сентинел
    `contractor_ref` (K5 — анонимный покупатель), заполненные `dept_group`/`cost_rub`
    (включая отрицательный — возвраты-нетто, знак проверяет приёмник, не схема)."""
    config, engine = migrated_db
    _seed_at_0016(engine, config)
    command.upgrade(config, TARGET)

    with engine.begin() as connection:
        _add_sales_batch(connection)
        _insert_one(connection, _sales_values(4, 1, contractor_ref=SENTINEL))
        _insert_one(
            connection,
            _sales_values(4, 2, dept_group="Ювелирный", cost_rub="-125.50"),
        )
        _insert_one(connection, _sales_values(4, 3, cost_rub="125.50"))

    with engine.connect() as connection:
        total = connection.execute(text("SELECT COUNT(*) FROM capture_row")).scalar_one()
        sales = connection.execute(
            text("SELECT COUNT(*) FROM capture_row WHERE grain = 'sales'")
        ).scalar_one()
    assert (total, sales) == (6, 3), "корректные формы всех зерён проходят"


@pytest.mark.parametrize(
    "overrides",
    [
        pytest.param({"contractor_ref": None}, id="contractor_ref_null"),
        pytest.param({"nomenclature_ref": None}, id="nomenclature_ref_null"),
        pytest.param({"series_ref": None}, id="series_ref_null"),
        pytest.param({"mass_fine_g": "1.000"}, id="mass_fine_g_filled"),
        pytest.param({"wh_type": "Розничное подразделение"}, id="wh_type_filled"),
        pytest.param({"warehouse_ref": SENTINEL}, id="warehouse_ref_filled"),
        pytest.param({"request_ref": bytes(16)}, id="detail_ref_filled"),
        pytest.param({"plan_type_name": "Ручной запуск"}, id="detail_name_filled"),
    ],
)
def test_check_rejects_malformed_sales_rows(migrated_db, overrides) -> None:
    config, engine = migrated_db
    _seed_at_0016(engine, config)
    command.upgrade(config, TARGET)
    with engine.begin() as connection:
        _add_sales_batch(connection)

    with pytest.raises(IntegrityError), engine.begin() as connection:
        _insert_one(connection, _sales_values(4, 2, **overrides))


@pytest.mark.parametrize(
    "column,value",
    [
        pytest.param("contractor_ref", CONTRACTOR_REF, id="contractor_ref"),
        pytest.param("dept_group", "Ювелирный", id="dept_group"),
        pytest.param("cost_rub", "10.00", id="cost_rub"),
    ],
)
def test_check_rejects_new_columns_on_other_grains(migrated_db, column, value) -> None:
    """Инвариант аддитивности: строки ЧУЖИХ зерён новых колонок не несут (NULL).
    Клетка ровно новая — прежние ветви этих колонок не упоминали, отвергает
    дополнение 0017, а не старое правило (базовые формы приняты сидом выше)."""
    config, engine = migrated_db
    _seed_at_0016(engine, config)
    command.upgrade(config, TARGET)

    # Одна из трёх новых колонок, заполненная у каждого из трёх прежних зерён
    # (summary — батч 1, detail — 2, balances — 3), отвергается ДОПОЛНЕНИЕМ 0017
    # (прежние ветви этих колонок не упоминали); базовые формы приняты сидом
    # выше — отвергает новая клетка, не старое правило.
    builders = (
        lambda row_no: _row_values(1, row_no, "summary"),
        lambda row_no: _row_values(2, row_no, "detail"),
        lambda row_no: _balances_values(3, row_no),
    )
    for build in builders:
        values = build(2)
        values[column] = value
        with (
            pytest.raises(IntegrityError, match=CHECK_CONSTRAINT_NAME),
            engine.begin() as connection,
        ):
            _insert_one(connection, values)

def test_check_keeps_previous_rules_for_other_grains(migrated_db) -> None:
    """Регресс: ветви прежних зерён не изменились — summary с заполненной ссылкой,
    detail с пустой и balances с заполненным измерением отвергаются ровно как
    до F20 («гарантия не меняется ни на бит»)."""
    config, engine = migrated_db
    _seed_at_0016(engine, config)
    command.upgrade(config, TARGET)

    with pytest.raises(IntegrityError), engine.begin() as connection:
        _insert_one(connection, _row_values(1, 99, "summary", request_ref=bytes(16)))
    with pytest.raises(IntegrityError), engine.begin() as connection:
        _insert_one(connection, _row_values(2, 99, "detail", plan_ref=None))
    with pytest.raises(IntegrityError), engine.begin() as connection:
        _insert_one(connection, _balances_values(3, 99, channel="Розница"))


# --- обратимость и guard ---------------------------------------------------------------------


def test_migration_is_reversible(migrated_db) -> None:
    """Up-down-up на непустых таблицах: строки прежних зерён живы, после отката
    sales отвергается и формы прежних зерён работают по СТАРОМУ тексту (дословно
    0012 — проверяется и приёмом NULL `wh_type`, которого не было на 0011),
    повторный upgrade возвращает четвёртую ветвь."""
    config, engine = migrated_db
    _seed_at_0016(engine, config)

    command.upgrade(config, TARGET)
    command.downgrade(config, PREVIOUS)

    row_columns = _columns(engine, "capture_row")
    for column in NEW_ROW_COLUMNS:
        assert column not in row_columns
    assert "checksum_cost_rub" not in _columns(engine, "capture_batch")
    assert "sales_limit" not in _columns(engine, "capture_purge_run")
    with engine.connect() as connection:
        total = connection.execute(text("SELECT COUNT(*) FROM capture_row")).scalar_one()
    assert total == 3, "откат не должен терять строки — только новые колонки"

    # Версия sales после отката — законна (CHECK на grain версии нет), строка — нет:
    # на 0016 новых колонок нет вовсе (вставка без них), sales не совпадает ни с одной ветвью.
    with engine.begin() as connection:
        _add_sales_batch(connection)
    with pytest.raises(IntegrityError), engine.begin() as connection:
        _insert_one(connection, _sales_values(4, 1), drop=NEW_ROW_COLUMNS)
    # Прежние формы живы после отката, включая NULL wh_type (состояние 0012, не 0011).
    with engine.begin() as connection:
        _insert_one(connection, _balances_values(3, 2, wh_type=None))

    command.upgrade(config, TARGET)
    row_columns = _columns(engine, "capture_row")
    for column in NEW_ROW_COLUMNS:
        assert column in row_columns and row_columns[column]["nullable"]
    with engine.begin() as connection:
        _insert_one(connection, _sales_values(4, 1))
        total = connection.execute(text("SELECT COUNT(*) FROM capture_row")).scalar_one()
    assert total == 5


def test_downgrade_refuses_when_sales_rows_exist(migrated_db) -> None:
    """Живые строки sales делают откат невыполнимым (DROP COLUMN с живыми значениями —
    тихая потеря) — отказ ДО изменения схемы, а не падение посреди неё (принцип III)."""
    config, engine = migrated_db
    _seed_at_0016(engine, config)
    command.upgrade(config, TARGET)
    with engine.begin() as connection:
        _add_sales_batch(connection)
        _insert_one(connection, _sales_values(4, 1))

    with pytest.raises(RuntimeError, match="grain='sales'"):
        command.downgrade(config, PREVIOUS)

    # Схема осталась на 0017: приём sales по-прежнему работает — отказ был до DDL.
    row_columns = _columns(engine, "capture_row")
    for column in NEW_ROW_COLUMNS:
        assert column in row_columns
    with engine.begin() as connection:
        _insert_one(connection, _sales_values(4, 2))


def _fill_dept_group_on_sales_row(connection) -> None:
    """Единственная строка, где новая колонка может быть заполнена, — sales:
    CHECK требует NULL у чужих зерён, значит `UPDATE` мимо sales-строки отвергла
    бы сам инвариант. Заполняем законно — sales со значением."""
    _add_sales_batch(connection)
    _insert_one(connection, _sales_values(4, 1))
    connection.execute(
        text("UPDATE capture_row SET dept_group = 'Ювелирный' WHERE capture_id = 4")
    )


def _fill_checksum_cost_rub(connection) -> None:
    connection.execute(
        text("UPDATE capture_batch SET checksum_cost_rub = '125.50' WHERE capture_id = 1")
    )


def _fill_sales_limit(connection) -> None:
    connection.execute(text(_RUN_INSERT_WITH_SALES_LIMIT))


@pytest.mark.parametrize(
    "fill,offender",
    [
        pytest.param(
            _fill_dept_group_on_sales_row,
            "capture_row.dept_group",
            id="capture_row_dept_group",
        ),
        pytest.param(
            _fill_checksum_cost_rub,
            "capture_batch.checksum_cost_rub",
            id="capture_batch_checksum_cost_rub",
        ),
        pytest.param(
            _fill_sales_limit,
            "capture_purge_run.sales_limit",
            id="capture_purge_run_sales_limit",
        ),
    ],
)
def test_downgrade_refuses_when_new_columns_are_filled(migrated_db, fill, offender) -> None:
    """Заполненная ЛЮБАЯ новая колонка (строка, версия, применённый лимит прогона) —
    утеря при откате; отказ до DDL, схема остаётся накатанной."""
    config, engine = migrated_db
    _seed_at_0016(engine, config)
    command.upgrade(config, TARGET)
    with engine.begin() as connection:
        fill(connection)

    with pytest.raises(RuntimeError, match=offender):
        command.downgrade(config, PREVIOUS)
    row_columns = _columns(engine, "capture_row")
    for column in NEW_ROW_COLUMNS:
        assert column in row_columns, "схема осталась накатанной — отказ до DDL, не после"


# --- целевой диалект (SQLite его не воспроизводит) ------------------------------------------


def test_check_condition_compiles_under_mssql_dialect() -> None:
    compiled = str(sa.text(MIGRATION_0017.CHECK_CONDITION).compile(dialect=mssql.dialect()))
    for branch in ("grain = 'summary'", "grain = 'detail'", "grain = 'balances'", "grain = 'sales'"):
        assert branch in compiled
    assert "contractor_ref IS NOT NULL" in compiled

    previous = str(
        sa.text(MIGRATION_0017.CHECK_CONDITION_PREVIOUS).compile(dialect=mssql.dialect())
    )
    assert "grain = 'sales'" not in previous


def test_replacement_ddl_compiles_under_mssql_dialect() -> None:
    """Исполняемая инструкция целиком (а не только текст предиката) компилируется под
    MS SQL: замена инварианта обязана валидировать уже лежащие строки (`WITH CHECK`)."""
    for condition in (MIGRATION_0017.CHECK_CONDITION, MIGRATION_0017.CHECK_CONDITION_PREVIOUS):
        ddl = (
            f"ALTER TABLE capture_row WITH CHECK ADD CONSTRAINT "
            f"{CHECK_CONSTRAINT_NAME} CHECK ({condition})"
        )
        compiled = str(sa.text(ddl).compile(dialect=mssql.dialect()))
        assert "WITH CHECK" in compiled
        assert CHECK_CONSTRAINT_NAME in compiled


def test_new_column_ddl_compiles_under_mssql_dialect() -> None:
    from sqlalchemy.schema import CreateColumn

    def _ddl(name: str, type_) -> str:
        # mssql-диалект генерирует DDL только для колонок, привязанных к таблице.
        table = sa.Table("probe", sa.MetaData(), sa.Column(name, type_))
        return str(CreateColumn(table.c[name]).compile(dialect=mssql.dialect()))

    assert _ddl("contractor_ref", MIGRATION_0017._REF_16).startswith(
        "contractor_ref BINARY(16)"
    )
    assert _ddl("dept_group", sa.Unicode(30)).startswith("dept_group NVARCHAR(30)")
    assert _ddl("cost_rub", sa.Numeric(18, 2)).startswith("cost_rub NUMERIC(18, 2)")
    assert _ddl("checksum_cost_rub", sa.Numeric(28, 2)).startswith(
        "checksum_cost_rub NUMERIC(28, 2)"
    )
    # `INTEGER` — каноническая компиляция sa.Integer под mssql (синоним INT в T-SQL);
    # суффикс NULL — флаг nullable колонки, не типа (канон 0014:205-227).
    assert _ddl("sales_limit", sa.Integer()).startswith("sales_limit INTEGER")


# --- сведение литералов (грабля F8.3: models ↔ миграция ↔ прежняя ревизия) ------------------


def _models_check_text() -> str:
    constraint = next(
        c
        for c in CaptureRow.__table__.constraints
        if isinstance(c, CheckConstraint) and c.name == CHECK_CONSTRAINT_NAME
    )
    return str(constraint.sqltext)


def test_check_literal_matches_models() -> None:
    """`db.models` и миграция обязаны нести ОДИН текст инварианта: модель строит схему
    тестов, миграция — схему боевой БД; расхождение ловится только здесь."""
    assert _models_check_text() == MIGRATION_0017.CHECK_CONDITION


def test_models_check_compiles_under_mssql_dialect() -> None:
    ddl = str(sa.schema.CreateTable(CaptureRow.__table__).compile(dialect=mssql.dialect()))
    assert MIGRATION_0017.CHECK_CONDITION in ddl


def test_downgrade_literal_is_verbatim_0012() -> None:
    """Downgrade возвращает прежний текст ДОСЛОВНО: состояние ревизии 0012 (F17.1),
    а не какой-либо иной пересказ прежних ветвей."""
    assert MIGRATION_0017.CHECK_CONDITION_PREVIOUS == MIGRATION_0012.CHECK_CONDITION

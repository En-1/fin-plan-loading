"""Приём зерна `sales` — факт продаж соседей, домен 2/Э4 (F20, окно 029).

Аддитивное расширение регистра захвата четвёртой гранулярностью (ТЗ соседей
`docs/task-specs/sales-capture-spec.md` + наш ответ, кейс-файл
`docs/task-specs/sales-capture-edge-cases.md` — согласовано 01.12, вариант (а)):

1. **Три nullable-колонки `capture_row`**: `contractor_ref` (`binary(16)`, сентинел пустой
   ссылки — 16 нулевых байт, прецедент balances-блока 0011), `dept_group` (`nvarchar(30)`
   NULL), `cost_rub` (`numeric(18,2)` NULL). БЭКФИЛЛА НЕТ: строки `sales` на бою не
   существуют, строки существующих зерён получают NULL — законное «колонок не существовало»
   (грабля «`ADD COLUMN NOT NULL DEFAULT` заполняет молча» не срабатывает по построению —
   колонки nullable и без DEFAULT).

2. **Колонка версии `capture_batch.checksum_cost_rub` `numeric(28,2)` NULL** — контрольная
   сумма меры, объявленной только для `sales` (паттерн REQ-5 F17); NULL у версий прочих
   зерён — «мера не заявлена», не ноль.

3. **Колонка журнала `capture_purge_run.sales_limit` `INT NULL`** (прецедент
   `balances_limit` миграции 0014): NULL у прогонов до F20 — «правило sales ещё не
   фиксировалось», а не «фиксировалось пустым».

4. **Четвёртая ветвь CHECK `ck_capture_row_grain_matches_references`** (инвариант
   ЗАМЕНЯЕТСЯ, второй CHECK не заводится — канон 0011): строка `sales` — `contractor_ref`
   заполнен (сентинел 16 нулей допускается — это значение, а не отсутствие),
   `dept_group`/`cost_rub` NULL допустимы (NULL-семантика источника), `mass_fine_g` NULL
   (wire-None, вариант (а) 01.12), detail- и balances-поля NULL, собственные ссылки зерна
   (`nomenclature_ref`, `series_ref`) NOT NULL. Ветви прежних зерён — прежние правила
   ПЛЮС «три новые колонки NULL» (инвариант аддитивности: чужие строки новых колонок не
   несут). Литералы models↔миграция — тройной сверкой теста (грабля F8.3).

**ГРАБЛЯ 10635 (`ONLINE = ON` после `UPDATE` при LOB) НЕ ПРИМЕНЯЕТСЯ:** миграция не
содержит `UPDATE` и не перестраивает индексы — только `ADD COLUMN` и замена CHECK.

**Ветвление по диалекту** — как в 0011/0012: MS SQL (замена CHECK отдельной инструкцией
`ALTER TABLE … WITH CHECK ADD CONSTRAINT`, валидирующей и уже лежащие строки) и SQLite
(`batch_alter_table`). Порядок шагов в `upgrade` не создаёт промежуточного состояния, в
котором старый CHECK отвергает существующие строки: прежние ветви не менялись, а новые
колонки до замены CHECK не видны его ветвям.

**Откат защищён от тихой потери данных** (канон 0011/0013/0014, принцип III):
`downgrade()` отказывает ДО любых DDL, если есть строки/версии `sales`, заполненные новые
колонки у строк или версий, либо применённый лимит `sales_limit` в журнале, — `DROP COLUMN`
с живыми значениями или утеря зафиксированного правила — тихая потеря, не рутина.

Revision ID: 0017_capture_sales
Revises: 0016_plan_version
Create Date: 2026-12-02
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.engine import Connection

revision: str = "0017_capture_sales"
down_revision: str | None = "0016_plan_version"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: Ссылка 1С: `BINARY(16)` на MS SQL (LargeBinary(16) без варианта компилируется в IMAGE
#: с потерянной длиной — грабля `_ref_type` в db.models и 0011).
_REF_16 = sa.LargeBinary(16).with_variant(sa.dialects.mssql.BINARY(16), "mssql")

#: Новые колонки (таблица, колонка). Порядок ОБЯЗАН быть согласован upgrade()/downgrade().
_NEW_ROW_COLUMNS: tuple[tuple[str, str], ...] = (
    ("capture_row", "contractor_ref"),
    ("capture_row", "dept_group"),
    ("capture_row", "cost_rub"),
    ("capture_batch", "checksum_cost_rub"),
    ("capture_purge_run", "sales_limit"),
)

#: Без `N`-префикса: литералы ASCII, implicit conversion в NVARCHAR на MS SQL безопасен, а
#: `N'...'` — синтаксис T-SQL, которого SQLite не понимает вовсе (канон 0009/0011).
CHECK_CONDITION = (
    "(grain = 'summary' AND request_ref IS NULL AND plan_ref IS NULL"
    " AND cw_ref IS NULL AND nomenclature_ref IS NULL"
    " AND contractor_ref IS NULL AND dept_group IS NULL AND cost_rub IS NULL)"
    " OR (grain = 'detail' AND request_ref IS NOT NULL AND plan_ref IS NOT NULL"
    " AND cw_ref IS NOT NULL AND nomenclature_ref IS NOT NULL"
    " AND contractor_ref IS NULL AND dept_group IS NULL AND cost_rub IS NULL)"
    " OR (grain = 'balances'"
    " AND channel IS NULL AND analytic_group_code IS NULL AND analytic_group_name IS NULL"
    " AND mass_fine_g IS NULL"
    " AND request_ref IS NULL AND request_name IS NULL AND plan_ref IS NULL"
    " AND plan_name IS NULL AND cw_ref IS NULL AND cw_name IS NULL"
    " AND plan_type_name IS NULL AND nomenclature_ref IS NOT NULL"
    " AND series_ref IS NOT NULL AND warehouse_ref IS NOT NULL AND warehouse_rest_ref IS NOT NULL"
    " AND contractor_ref IS NULL AND dept_group IS NULL AND cost_rub IS NULL)"
    " OR (grain = 'sales'"
    " AND request_ref IS NULL AND request_name IS NULL"
    " AND plan_ref IS NULL AND plan_name IS NULL"
    " AND cw_ref IS NULL AND cw_name IS NULL AND plan_type_name IS NULL"
    " AND warehouse_ref IS NULL AND warehouse_rest_ref IS NULL"
    " AND wh_type IS NULL AND wh_type_rest IS NULL AND mass_fine_g IS NULL"
    " AND contractor_ref IS NOT NULL"
    " AND nomenclature_ref IS NOT NULL AND series_ref IS NOT NULL)"
)
#: Прежний текст инварианта — ДОСЛОВНО состояние ревизии 0012 (F17.1); откат возвращает его.
CHECK_CONDITION_PREVIOUS = (
    "(grain = 'summary' AND request_ref IS NULL AND plan_ref IS NULL"
    " AND cw_ref IS NULL AND nomenclature_ref IS NULL)"
    " OR (grain = 'detail' AND request_ref IS NOT NULL AND plan_ref IS NOT NULL"
    " AND cw_ref IS NOT NULL AND nomenclature_ref IS NOT NULL)"
    " OR (grain = 'balances'"
    " AND channel IS NULL AND analytic_group_code IS NULL AND analytic_group_name IS NULL"
    " AND mass_fine_g IS NULL"
    " AND request_ref IS NULL AND request_name IS NULL AND plan_ref IS NULL"
    " AND plan_name IS NULL AND cw_ref IS NULL AND cw_name IS NULL"
    " AND plan_type_name IS NULL AND nomenclature_ref IS NOT NULL"
    " AND series_ref IS NOT NULL AND warehouse_ref IS NOT NULL AND warehouse_rest_ref IS NOT NULL)"
)
CHECK_CONSTRAINT_NAME = "ck_capture_row_grain_matches_references"


def _is_mssql(bind: Connection) -> bool:
    """Единственное место, решающее «этот диалект умеет прямой ALTER/drop CHECK вне batch»."""
    return bind.dialect.name == "mssql"


def _assert_no_sales_data(bind: Connection) -> None:
    """Остановиться, если откат урезал бы живые данные sales, а не пустышку.

    Тихая потеря боевых значений при `DROP COLUMN` и утеря зафиксированного применённого
    правила `sales_limit` запрещены принципом III; отказ ДО любых DDL оставляет схему
    накатанной — точка принятия решения, а не полуоткат (канон 0011/0013/0014).
    """
    offenders: list[str] = []
    sales_rows = bind.execute(
        sa.text("SELECT COUNT(*) FROM capture_row WHERE grain = 'sales'")
    ).scalar_one()
    sales_batches = bind.execute(
        sa.text("SELECT COUNT(*) FROM capture_batch WHERE grain = 'sales'")
    ).scalar_one()
    if sales_rows or sales_batches:
        offenders.append(
            f"grain='sales': {sales_batches} версий / {sales_rows} строк"
        )
    for table, column in _NEW_ROW_COLUMNS:
        filled = bind.execute(
            sa.text(f"SELECT COUNT(*) FROM {table} WHERE {column} IS NOT NULL")
        ).scalar_one()
        if filled:
            offenders.append(f"{table}.{column}={filled}")
    if offenders:
        raise RuntimeError(
            "Откат снял бы живые данные sales, а не пустышку: "
            f"{', '.join(offenders)}. Требуется отдельное решение, а не тихая потеря "
            "боевых значений (принцип III)."
        )


def upgrade() -> None:
    bind = op.get_bind()

    # --- 1. Новые колонки (nullable, без DEFAULT, без бэкфилла) --------------------------
    op.add_column("capture_row", sa.Column("contractor_ref", _REF_16, nullable=True))
    op.add_column("capture_row", sa.Column("dept_group", sa.Unicode(length=30), nullable=True))
    op.add_column("capture_row", sa.Column("cost_rub", sa.Numeric(18, 2), nullable=True))
    op.add_column("capture_batch", sa.Column("checksum_cost_rub", sa.Numeric(28, 2), nullable=True))
    op.add_column("capture_purge_run", sa.Column("sales_limit", sa.Integer(), nullable=True))

    # --- 2. Четвёртая ветвь CHECK-инварианта формы строки (то же имя) --------------------
    if _is_mssql(bind):
        op.drop_constraint(CHECK_CONSTRAINT_NAME, "capture_row", type_="check")
        op.execute(
            sa.text(
                f"ALTER TABLE capture_row WITH CHECK ADD CONSTRAINT "
                f"{CHECK_CONSTRAINT_NAME} CHECK ({CHECK_CONDITION})"
            )
        )
    else:
        with op.batch_alter_table("capture_row") as batch:
            batch.drop_constraint(CHECK_CONSTRAINT_NAME, type_="check")
            batch.create_check_constraint(CHECK_CONSTRAINT_NAME, sa.text(CHECK_CONDITION))


def downgrade() -> None:
    bind = op.get_bind()
    _assert_no_sales_data(bind)

    # Обратный порядок относительно upgrade(): CHECK → новые колонки.
    if _is_mssql(bind):
        op.drop_constraint(CHECK_CONSTRAINT_NAME, "capture_row", type_="check")
        op.execute(
            sa.text(
                f"ALTER TABLE capture_row WITH CHECK ADD CONSTRAINT "
                f"{CHECK_CONSTRAINT_NAME} CHECK ({CHECK_CONDITION_PREVIOUS})"
            )
        )
    else:
        with op.batch_alter_table("capture_row") as batch:
            batch.drop_constraint(CHECK_CONSTRAINT_NAME, type_="check")
            batch.create_check_constraint(
                CHECK_CONSTRAINT_NAME, sa.text(CHECK_CONDITION_PREVIOUS)
            )

    op.drop_column("capture_purge_run", "sales_limit")
    op.drop_column("capture_batch", "checksum_cost_rub")
    op.drop_column("capture_row", "cost_rub")
    op.drop_column("capture_row", "dept_group")
    op.drop_column("capture_row", "contractor_ref")

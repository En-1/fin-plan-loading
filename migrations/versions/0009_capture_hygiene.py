"""Гигиена схемы регистра выборки: `PAGE`-сжатие индексов и структурный инвариант гранулярности (F8.3).

Два независимых по смыслу, но объединённых в одну ревизию предмета (постановка заказчика — проект
ФинПлан, редакция 4 от 2026-08-25, `docs/task-specs/f8-3-capture-nullability.md`; наш выбор конструкции
— `docs/task-specs/f8-3-capture-nullability.review.md`, вариант A):

1. **`PAGE`-сжатие** всех индексов `capture_batch` и `capture_row` на MS SQL. Бюджет контракта
   потребителя «≈0,2 ГБ на недельный слой при 5–6 хранимых версиях» держится именно на сжатии — без
   него одна недельная версия занимает ~70 МБ несжатыми.

2. **Структурный инвариант гранулярности** (вариант A — денормализация): `capture_row` получает
   собственную колонку `grain`, копирующую гранулярность версии-родителя; на `capture_batch` заводится
   `UNIQUE(capture_id, grain)`; одноколоночный `fk_capture_row_batch` заменяется составным
   `capture_row(capture_id, grain) → capture_batch(capture_id, grain)`; поверх — однострочный
   `CHECK WITH CHECK`, отклоняющий строку, чья форма (заполненность четырёх ссылочных колонок) не
   соответствует её `grain`. До этой миграции соответствие держалось ИСКЛЮЧИТЕЛЬНО формой транспорта
   одного клиента (`csv_reader.COLUMNS_BY_GRAIN`) — второй писатель или ручной DML могли создать
   строку с чужой гранулярностью незамеченно.

**Боевые данные под миграцией.** На момент разработки в `capture_row` — 185 091 строка (729 `summary`
+ 184 362 `detail`, проверено read-only каналом `mssql` непосредственно перед планированием; число
менялось в 254 раза между заключением и редакцией 4 постановки, поэтому здесь не захардкожено нигде —
бэкфилл считает фактическое число строк САМ, непосредственно перед собственным исполнением).

**Порядок шагов принципиален** (см. `specs/015-gigiena-shemy-zahvata/research.md`, §2): колонка
добавляется NULLABLE (грабля «`ADD COLUMN NOT NULL DEFAULT` заполняет строки МОЛЧА») → бэкфилл со
сверкой `rowcount`, порциями по ЛОКАЛЬНОМУ (внутри `capture_id`) диапазону `row_no` (грабля «у захвата
ключ порции локальный, не сквозной, в отличие от планового регистра») → `NOT NULL` → `UNIQUE` на
родителе (необходимое условие для следующего шага) → составной FK → `CHECK WITH CHECK` → **сжатие
ПОСЛЕДНИМ**. Сжатие сознательно поставлено ПОСЛЕ `UNIQUE`, а не первым (как в первой редакции этой
миграции): на MS SQL `ADD CONSTRAINT ... UNIQUE` создаёт СОБСТВЕННЫЙ nonclustered-индекс, который не
наследует сжатие более раннего `ALTER INDEX ALL` — тот же риск, что заключение владельца называет
«будущие индексы сжатие не наследуют» (`f8-3-capture-nullability.review.md`, З-9), только сработавший
бы не в следующей миграции, а в ЭТОЙ ЖЕ. Сжимая последним шагом, ревизия накрывает все индексы обеих
таблиц, какие бы они ни были на этот момент, а не только существовавшие до денормализации.
Найдено `/speckit-review` перед MR.

**Ветвление по диалекту обязательно и в обе стороны.** SQLite не имеет ни `DATA_COMPRESSION`, ни
`CHECK ... WITH CHECK` как отдельного понятия (пересборка таблицы в batch-режиме валидирует ограничение
на всех существующих строках сама), ни прямого `ALTER COLUMN`/`DROP CONSTRAINT`/`ADD CONSTRAINT` вне
`batch_alter_table`. Постусловие «сжатие включено» на SQLite НЕ ВОСПРОИЗВОДИТСЯ вовсе — оба факта, из-за
которых первый деплой упал, обнаружились только на бою (см. ниже).

**`ONLINE = ON` у `capture_batch` СНЯТ — деплой 2026-09-18 упал на этом.** MS SQL, ошибка **10635**:
`ALTER INDEX ... REBUILD WITH (ONLINE = ON)` отклоняет индекс с LOB-колонкой, если в ТОЙ ЖЕ транзакции
раньше были операции обновления. Кластерный PK `capture_batch` содержит ВСЕ колонки таблицы, включая
две `nvarchar(MAX)` (`unknown_group_codes`, `source_diagnostics`), то есть «содержит LOB» неявно; а
alembic ведёт всю ревизию одной транзакцией, и бэкфилл `grain` выше — ровно то «обновление перед»,
которое ловит 10635. У `capture_row` LOB-колонок нет (`sys.columns`, `max_length = -1` ни у одной), там
`ONLINE` остаётся. Подробности и два отвергнутых альтернативных выхода (перенести сжатие раньше — вернёт
находку review про `UNIQUE`; вынести в `AUTOCOMMIT` — оставит частично применённую ревизию при отказе) —
`docs/pitfalls.md`, пункт «`ALTER INDEX … REBUILD (ONLINE = ON)` падает после `UPDATE`, если в индексе
есть LOB». Постусловие `_assert_all_indexes_compressed` — страховка сверх причины отказа: явный отказ
миграции при любом несжатом индексе, а не тихий «почти успех».

Миграция НЕ является чисто структурной в режиме `--sql`: бэкфилл требует прочитать текущее состояние
данных (число строк, состав версий) до генерации `UPDATE`, поэтому offline-режим для неё не применим.

Revision ID: 0009_capture_hygiene
Revises: 0008_mass_fine_measure
Create Date: 2026-09-18
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.engine import Connection

revision: str = "0009_capture_hygiene"
down_revision: str | None = "0008_mass_fine_measure"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: Размер порции бэкфилла — тот же канон, что у порционных операций регистра захвата
#: (`app.config.capture_purge_chunk_rows`, `csv_reader.CHUNK_ROWS`): миграции не импортируют
#: `app.config`, поэтому константа локальна и совпадает по значению, не по ссылке.
CHUNK_ROWS = 5_000

#: Без `N`-префикса: литералы ASCII, implicit conversion в NVARCHAR на MS SQL безопасен, а
#: `N'...'` — синтаксис T-SQL, которого SQLite (используемый тем же условием в batch-режиме
#: ниже) не понимает вовсе.
CHECK_CONDITION = (
    "(grain = 'summary' AND request_ref IS NULL AND plan_ref IS NULL"
    " AND cw_ref IS NULL AND nomenclature_ref IS NULL)"
    " OR (grain = 'detail' AND request_ref IS NOT NULL AND plan_ref IS NOT NULL"
    " AND cw_ref IS NOT NULL AND nomenclature_ref IS NOT NULL)"
)
CHECK_CONSTRAINT_NAME = "ck_capture_row_grain_matches_references"

_CAPTURE_BATCH = sa.table(
    "capture_batch", sa.column("capture_id", sa.Integer), sa.column("grain", sa.Unicode)
)
_CAPTURE_ROW = sa.table(
    "capture_row",
    sa.column("capture_id", sa.Integer),
    sa.column("row_no", sa.Integer),
    sa.column("grain", sa.Unicode),
)


def _is_mssql(bind: Connection) -> bool:
    """Единственное место, решающее «этот диалект умеет сжатие/`WITH CHECK`/прямой `ALTER COLUMN`»."""
    return bind.dialect.name == "mssql"


def _assert_all_indexes_compressed(bind: Connection) -> None:
    """Постусловие: после перестроения ни один индекс `capture_batch`/`capture_row` не остался
    несжатым. Только на MS SQL — на SQLite `DATA_COMPRESSION` не существует, и REBUILD там не
    выполняется вовсе (см. `_is_mssql`), поэтому и постусловию нечего проверять.

    Найдено деплоем 2026-09-18 (ошибка 10635, `docs/pitfalls.md`): `ONLINE = ON` на индексе с
    LOB-колонкой падает после `UPDATE` в той же транзакции. Постусловие — не замена причины отказа
    (её лечит снятие `ONLINE` у `capture_batch` ниже), а страховка на случай, если сжатие СБОРКИ
    индекса тихо не удалось по любой другой причине: несжатый индекс в проде хуже громкого отказа
    миграции.
    """
    if not _is_mssql(bind):
        return
    offenders = bind.execute(
        sa.text(
            "SELECT t.name, i.name, p.data_compression_desc "
            "FROM sys.indexes i "
            "JOIN sys.partitions p ON p.object_id = i.object_id AND p.index_id = i.index_id "
            "JOIN sys.tables t ON t.object_id = i.object_id "
            "WHERE t.name IN ('capture_batch', 'capture_row') "
            "AND p.data_compression_desc <> 'PAGE'"
        )
    ).all()
    if offenders:
        details = ", ".join(f"{table}.{index}={compression}" for table, index, compression in offenders)
        raise RuntimeError(
            f"Сжатие PAGE не применилось ко всем индексам capture_batch/capture_row: {details}. "
            "Миграция остановлена — несжатый индекс в проде хуже отказа."
        )


def _reconcile(expected: int, actual: int, *, what: str) -> None:
    """Отказ вместо молчаливого успеха при расхождении посчитанного и фактического числа строк.

    Не обращается к БД — чистая функция, юнит-тестируется в изоляции
    (`tests/test_migration_0009_capture_hygiene.py`).
    """
    if expected != actual:
        raise RuntimeError(
            f"{what}: ожидалось {expected} строк, фактически обработано {actual}. "
            "Расхождение останавливает миграцию — молчаливый бэкфилл на неверном "
            "предусловии хуже отказа (грабля «ADD COLUMN NOT NULL DEFAULT заполняет молча»)."
        )


def _backfill_grain(bind: Connection, *, chunk_rows: int) -> None:
    """Заполнить `capture_row.grain` из `capture_batch.grain` — порциями, по версии за раз.

    Число строк, требующих заполнения, считается ЗДЕСЬ, непосредственно перед исполнением, а не
    берётся из спецификации или заключения: на боевом контуре оно менялось в 254 раза между
    редакциями постановки (729 → 185 091).

    Порция — диапазон `row_no` ВНУТРИ ОДНОГО `capture_id`: ключ порции у регистра захвата
    ЛОКАЛЬНЫЙ (в отличие от планового регистра, где он сквозной), см. `docs/pitfalls.md`. Тот же
    приём, что `delete_rows_in_chunks` в `src/app/capture/purge.py`, только `UPDATE` вместо
    `DELETE`, и значение, которое пишет порция, — литерал `grain` конкретной версии, а не джойн
    (портируемо между диалектами без `UPDATE ... FROM`, синтаксис которого у них разный).
    """
    total_before = bind.execute(
        sa.select(sa.func.count())
        .select_from(_CAPTURE_ROW)
        .where(_CAPTURE_ROW.c.grain.is_(None))
    ).scalar_one()

    total_updated = 0
    versions = bind.execute(
        sa.select(_CAPTURE_BATCH.c.capture_id, _CAPTURE_BATCH.c.grain)
    ).all()
    for capture_id, grain in versions:
        bounds = bind.execute(
            sa.select(
                sa.func.min(_CAPTURE_ROW.c.row_no), sa.func.max(_CAPTURE_ROW.c.row_no)
            ).where(
                _CAPTURE_ROW.c.capture_id == capture_id, _CAPTURE_ROW.c.grain.is_(None)
            )
        ).one()
        start, bound = bounds
        if bound is None:
            continue  # версия без строк, ждущих бэкфилла — не ошибка (edge case spec.md).

        version_updated = 0
        upper = start - 1
        while upper < bound:
            upper = min(upper + chunk_rows, bound)
            result = bind.execute(
                _CAPTURE_ROW.update()
                .where(
                    _CAPTURE_ROW.c.capture_id == capture_id,
                    _CAPTURE_ROW.c.row_no <= upper,
                    _CAPTURE_ROW.c.grain.is_(None),
                )
                .values(grain=grain)
            )
            version_updated += result.rowcount or 0
        total_updated += version_updated

    _reconcile(total_before, total_updated, what="Бэкфилл grain у capture_row")


def upgrade() -> None:
    bind = op.get_bind()

    # --- 1. Денормализация grain (REQ-2, вариант A) ---------------------------------------
    op.add_column("capture_row", sa.Column("grain", sa.Unicode(length=10), nullable=True))

    _backfill_grain(bind, chunk_rows=CHUNK_ROWS)

    if _is_mssql(bind):
        op.alter_column(
            "capture_row", "grain", existing_type=sa.Unicode(length=10), nullable=False
        )
        op.create_unique_constraint(
            "uq_capture_batch_capture_id_grain", "capture_batch", ["capture_id", "grain"]
        )
        op.drop_constraint("fk_capture_row_batch", "capture_row", type_="foreignkey")
        op.create_foreign_key(
            "fk_capture_row_batch_grain",
            "capture_row",
            "capture_batch",
            ["capture_id", "grain"],
            ["capture_id", "grain"],
        )
        op.execute(
            sa.text(
                f"ALTER TABLE capture_row WITH CHECK ADD CONSTRAINT "
                f"{CHECK_CONSTRAINT_NAME} CHECK ({CHECK_CONDITION})"
            )
        )
    else:
        with op.batch_alter_table("capture_batch") as batch:
            batch.create_unique_constraint(
                "uq_capture_batch_capture_id_grain", ["capture_id", "grain"]
            )
        with op.batch_alter_table("capture_row") as batch:
            batch.alter_column(
                "grain", existing_type=sa.Unicode(length=10), nullable=False
            )
            batch.drop_constraint("fk_capture_row_batch", type_="foreignkey")
            batch.create_foreign_key(
                "fk_capture_row_batch_grain",
                "capture_batch",
                ["capture_id", "grain"],
                ["capture_id", "grain"],
            )
            batch.create_check_constraint(CHECK_CONSTRAINT_NAME, sa.text(CHECK_CONDITION))

    # --- 2. PAGE-сжатие (REQ-1) — ПОСЛЕДНИМ шагом, а не первым --------------------------
    # Обязательно после `UNIQUE(capture_id, grain)` (шаг 1): на MS SQL этот констрейнт создаёт
    # СОБСТВЕННЫЙ nonclustered-индекс, который НЕ наследует сжатие более раннего `ALTER INDEX
    # ALL` (грабля из заключения владельца, `f8-3-capture-nullability.review.md`, З-9:
    # «будущие индексы сжатие не наследуют» — здесь этот риск сработал бы не в СЛЕДУЮЩЕЙ
    # миграции, а в ЭТОЙ ЖЕ). Сжимая последним, накрываем ВСЕ индексы обеих таблиц, какие бы
    # они ни были на момент этого шага, а не только те, что существовали до денормализации.
    if _is_mssql(bind):
        # `ONLINE = ON` СНЯТ у capture_batch — не церемония, а необходимость: её кластерный PK
        # содержит две nvarchar(MAX) (unknown_group_codes, source_diagnostics), то есть содержит
        # LOB, а alembic ведёт всю ревизию в ОДНОЙ транзакции — значит бэкфилл выше и есть то самое
        # «обновление перед онлайн-операцией», которое MS SQL отклоняет ошибкой 10635 (см.
        # `docs/pitfalls.md`). Цена нулевая: таблица версий — единицы строк, ONLINE там был чистой
        # церемонией. У capture_row LOB-колонок нет (проверено по sys.columns), поэтому ONLINE
        # остаётся — на 185 тыс.+ строках блокировка на время перестроения нежелательна.
        op.execute(sa.text("ALTER INDEX ALL ON capture_batch REBUILD WITH (DATA_COMPRESSION = PAGE)"))
        op.execute(
            sa.text(
                "ALTER INDEX ALL ON capture_row REBUILD WITH (DATA_COMPRESSION = PAGE, ONLINE = ON)"
            )
        )
        _assert_all_indexes_compressed(bind)


def downgrade() -> None:
    bind = op.get_bind()

    # Обратный порядок относительно upgrade(): CHECK → составной FK (вернуть одноколоночный) →
    # UNIQUE на родителе → колонка grain (данные колонки не сохраняются осознанно — она
    # производная, восстановима повторным бэкфиллом при повторном upgrade).
    if _is_mssql(bind):
        op.drop_constraint(CHECK_CONSTRAINT_NAME, "capture_row", type_="check")
        op.drop_constraint("fk_capture_row_batch_grain", "capture_row", type_="foreignkey")
        op.create_foreign_key(
            "fk_capture_row_batch", "capture_row", "capture_batch", ["capture_id"], ["capture_id"]
        )
        op.drop_column("capture_row", "grain")
        op.drop_constraint(
            "uq_capture_batch_capture_id_grain", "capture_batch", type_="unique"
        )
    else:
        with op.batch_alter_table("capture_row") as batch:
            batch.drop_constraint(CHECK_CONSTRAINT_NAME, type_="check")
            batch.drop_constraint("fk_capture_row_batch_grain", type_="foreignkey")
            batch.create_foreign_key(
                "fk_capture_row_batch", "capture_batch", ["capture_id"], ["capture_id"]
            )
            batch.drop_column("grain")
        with op.batch_alter_table("capture_batch") as batch:
            batch.drop_constraint("uq_capture_batch_capture_id_grain", type_="unique")

    if _is_mssql(bind):
        op.execute(
            sa.text("ALTER INDEX ALL ON capture_row REBUILD WITH (DATA_COMPRESSION = NONE)")
        )
        op.execute(
            sa.text("ALTER INDEX ALL ON capture_batch REBUILD WITH (DATA_COMPRESSION = NONE)")
        )

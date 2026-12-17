"""Модели БД app_fin_plan_db.

Заготовка сервиса содержит раздел «Справочники» — три базовых справочника
финансового планирования. Схема намеренно плоская: заготовка задаёт каркас
(типы, миграции, CRUD, UI), прикладные сущности плана добавляются отдельными
спецификациями.

Строковые поля — NVARCHAR (Unicode), т.к. значения на русском.
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    Text,
    Unicode,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects import mssql
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.sql.functions import FunctionElement


class Base(DeclarativeBase):
    pass


def _bigint_identity() -> object:
    """BIGINT-идентификатор для append-only таблиц.

    На MS SQL — BIGINT IDENTITY; на SQLite (тесты) BIGINT PRIMARY KEY не является
    алиасом rowid и не автоинкрементится, поэтому там подменяем на INTEGER.
    """
    return BigInteger().with_variant(Integer(), "sqlite")


def _loaded_at_type() -> object:
    """DATETIME2 на MS SQL; DATETIME на SQLite (тесты)."""
    return DateTime(timezone=False).with_variant(mssql.DATETIME2(), "mssql")


class db_now(FunctionElement):  # noqa: N801  (SQL-функция, а не класс в смысле Python)
    """Момент времени СУБД для DML: `SYSDATETIME()` на MS SQL, `CURRENT_TIMESTAMP` иначе.

    Нужен потому, что `func.now()` на MS SQL компилируется в `CURRENT_TIMESTAMP` — это тип
    `DATETIME` с округлением до 1/300 секунды (~3,3 мс). В колонку `DATETIME2` он запишется
    без ошибки, поэтому расхождение обнаруживается только на боевой БД — тот же класс
    граблей, что подмена `UnicodeText` на `NTEXT`.

    Для `server_default` эту роль играет `sa.text("(SYSDATETIME())")` в миграциях; здесь —
    для значений, которые ставит `UPDATE` (журнал удалений, F8.2). Без этого `finished_at`
    прогона мог бы оказаться МЕНЬШЕ его же `started_at`, взятого из точного `SYSDATETIME()`,
    и длительность прогона получилась бы отрицательной.
    """

    type = DateTime(timezone=False)
    inherit_cache = True


@compiles(db_now)
def _db_now_default(element, compiler, **kw) -> str:  # noqa: ANN001
    return "CURRENT_TIMESTAMP"


@compiles(db_now, "mssql")
def _db_now_mssql(element, compiler, **kw) -> str:  # noqa: ANN001
    return "SYSDATETIME()"


def _as_of_type() -> object:
    """Момент захвата: DATETIME2(6) на MS SQL; DATETIME на SQLite (тесты).

    Микросекунды значимы: `as_of` — идентичность версии захвата, и два прогона
    одного дня различаются именно долями секунды (09:00:42.123456).
    """
    return DateTime(timezone=False).with_variant(mssql.DATETIME2(precision=6), "mssql")


def _document_type() -> object:
    """Текст произвольной длины: NVARCHAR(max) на MS SQL; TEXT на SQLite.

    Именно `Unicode(None)`, а НЕ `UnicodeText`: последний компилируется на MS SQL в
    устаревший `NTEXT` (проверено), который нельзя ни сравнивать, ни индексировать
    и который Microsoft объявила подлежащим удалению.
    """
    return Unicode(None).with_variant(Text(), "sqlite")


def _ref_type() -> object:
    """Ссылка 1С: BINARY(16) на MS SQL; BLOB на SQLite (тесты).

    Вариант обязателен: `LargeBinary(16)` компилируется на MS SQL в устаревший `IMAGE`
    (проверено), а не в BINARY(16) — длина при этом молча теряется.
    """
    return LargeBinary(16).with_variant(mssql.BINARY(16), "mssql")


class TimestampMixin:
    """Служебные поля аудита. server_default — время СУБД, не приложения."""

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class Cfo(Base, TimestampMixin):
    """Центр финансовой ответственности."""

    __tablename__ = "dict_cfo"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(Unicode(50), nullable=False, unique=True, index=True)
    name: Mapped[str] = mapped_column(Unicode(255), nullable=False)
    parent_code: Mapped[str | None] = mapped_column(Unicode(50), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class BudgetItem(Base, TimestampMixin):
    """Статья бюджета (доход / расход)."""

    __tablename__ = "dict_budget_item"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(Unicode(50), nullable=False, unique=True, index=True)
    name: Mapped[str] = mapped_column(Unicode(255), nullable=False)
    # income | expense — тип статьи; валидируется на уровне API (см. DICT_REGISTRY).
    kind: Mapped[str] = mapped_column(Unicode(20), nullable=False, default="expense")
    group_name: Mapped[str | None] = mapped_column(Unicode(255), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class Currency(Base, TimestampMixin):
    """Валюта."""

    __tablename__ = "dict_currency"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(Unicode(3), nullable=False, unique=True, index=True)
    name: Mapped[str] = mapped_column(Unicode(255), nullable=False)
    symbol: Mapped[str | None] = mapped_column(Unicode(10), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


# ---------------------------------------------------------------------------
# Регистр «План выпуска» (F2) — справочники измерений, журнал загрузок, факт.
# Схема — контракт (принцип I); версионируемая append-only загрузка (принцип III).
# Финализация имён/типов из data-model.md (specs/001-registr-plan-vypuska).
# ---------------------------------------------------------------------------


class PlanIndicator(Base, TimestampMixin):
    """Показатель плана (локальный справочник). Старт: {«План выпуска»}."""

    __tablename__ = "dict_plan_indicator"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(Unicode(50), nullable=False, unique=True, index=True)
    name: Mapped[str] = mapped_column(Unicode(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class PlanKind(Base, TimestampMixin):
    """Вид плана (локальный справочник). {Годовой, Оперативный}.

    Имя коллидирует с `Справочники.КлассификаторВидовПланов` источника (там —
    продуктовые линии); наша ось — тип планового цикла, не продуктовая линия.
    """

    __tablename__ = "dict_plan_kind"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(Unicode(50), nullable=False, unique=True, index=True)
    name: Mapped[str] = mapped_column(Unicode(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class PlanDirection(Base, TimestampMixin):
    """Направление (локальный справочник). Вкл. сентинел «Итого».

    «Итого» — сентинел оперативного плана без разбивки по направлению; это НЕ
    агрегат годового файла «ИТОГ» (тот не грузится вовсе).
    """

    __tablename__ = "dict_plan_direction"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(Unicode(50), nullable=False, unique=True, index=True)
    name: Mapped[str] = mapped_column(Unicode(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class PlanContractType(Base, TimestampMixin):
    """Вид договора (локальный справочник, F9.1). {С давальцем, С покупателем}.

    ШЕСТОЕ измерение регистра. Разрез несёт плоская раскладка плана продаж; раскладки без
    него описывают планы под покупателя, поэтому значение по умолчанию — «С покупателем».

    Это **утверждение о факте**, а не сентинел «не разбито» (решение владельца, task-spec F9
    редакция 2): для уже загруженных планов выпуска оно означает «эти планы — под покупателя».
    Если у выпуска однажды появится собственный разрез по виду договора, прежние строки
    придётся трактовать аккуратно — нейтральный сентинел («Все») был бы мягче, но выбран
    реальный факт.
    """

    __tablename__ = "dict_plan_contract_type"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(Unicode(50), nullable=False, unique=True, index=True)
    name: Mapped[str] = mapped_column(Unicode(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class PlanMeasure(Base, TimestampMixin):
    """Мера (ресурс) регистра: единица и аддитивность — данными, а не соглашением (F9.1).

    `code` — ЛАТИНИЦА и совпадает с ИМЕНЕМ КОЛОНКИ-ресурса `plan_output_fact` (в отличие от
    прочих локальных справочников, где `code == метка`). Это осознанно: код меры — не
    бизнес-метка, а идентификатор ресурса, по которому валидация записи сопоставляет
    объявление с физической колонкой. Кириллический код потребовал бы второй таблицы
    соответствия «метка → колонка», живущей в коде, — ровно того неявного правила, которое
    F9.1 устраняет. Согласованность закрыта тестом (`tests/test_schema_plan_output.py`).

    `is_additive` нужен потому, что дефект «сложили месяцы» не падает, а молча меняет числа:
    потребитель не обязан догадываться, что оборачиваемость — отношение, а не количество.
    """

    __tablename__ = "dict_plan_measure"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(Unicode(50), nullable=False, unique=True, index=True)
    name: Mapped[str] = mapped_column(Unicode(255), nullable=False)
    unit: Mapped[str] = mapped_column(Unicode(50), nullable=False)
    is_additive: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class PlanIndicatorMeasure(Base, TimestampMixin):
    """Объявление «показатель → допустимые меры» (F9.1) — правило ДАННЫМИ.

    Пока показатель был один, «какие меры осмысленны» было очевидно. С четырьмя показателями
    это правило превращается в фольклор, который нечем проверить, — и нарушается молча
    (строка «Плана остатков» с выручкой не падает нигде). Здесь оно проверяемо дёшево:
    показатель есть в самой строке регистра.

    Составной PK: связка не имеет собственной сущности, суррогатный ключ ей не нужен, а
    `(indicator_code, measure_code)` сам запрещает дубль объявления.
    """

    __tablename__ = "plan_indicator_measure"

    indicator_code: Mapped[str] = mapped_column(
        Unicode(50),
        ForeignKey("dict_plan_indicator.code", name="fk_plan_indicator_measure_indicator"),
        primary_key=True,
    )
    measure_code: Mapped[str] = mapped_column(
        Unicode(50),
        ForeignKey("dict_plan_measure.code", name="fk_plan_indicator_measure_measure"),
        primary_key=True,
    )


class AnalyticGroup(Base, TimestampMixin):
    """Аналитическая группа — ЛОКАЛЬНОЕ ЗЕРКАЛО источника.

    Источник: `bigsoft5_bi_storage.dbo.Справочники.АналитическиеГруппы`
    (read-only, отдельный сервер — учётка/топология в research.md/skeleton-map).
    FK через границу серверов невозможен → зеркало по натуральному ключу `Код`
    (NVARCHAR(5)); синхронизация зеркала с источником — вне F2.
    """

    __tablename__ = "dict_analytic_group"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(Unicode(5), nullable=False, unique=True, index=True)
    name: Mapped[str] = mapped_column(Unicode(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class ScrapRate(Base, TimestampMixin):
    """% планового брака аналитической группы (033/REQ-3) — справочник БЕЗ периода.

    Доля планового брака группы (ДОЛЯ, не проценты: 0.05 = 5%) закрывает месяц
    as_of рабочего значения брака (REQ-4: max(факт, фактЗапуск × %АГ)).
    Редактируется владельцем через экран справочников (`DICTIONARIES`); сид
    миграции 0022 пуст. Отсутствие записи = 0% — NULL-политика операндов
    (прогноз 0, рабочее = факт), чтение не падает.
    """

    __tablename__ = "dict_scrap_rate"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    analytic_group_code: Mapped[str] = mapped_column(
        Unicode(5),
        ForeignKey("dict_analytic_group.code", name="fk_dict_scrap_rate_analytic_group"),
        nullable=False,
        unique=True,
    )
    #: NUMERIC(6,4): доли до 0.9999 с точностью 0.0001 (0.05 = 5% брака).
    rate: Mapped[Decimal] = mapped_column(Numeric(6, 4), nullable=False)


class LoadBatch(Base):
    """Журнал загрузок / версия (append-only) — аудит и версионирование (III).

    Одна запись = одна загрузка = одна версия. Текущая версия строки регистра
    определяется через `max(loaded_at)` по кортежу измерений (status — аудит
    исхода загрузки, НЕ флаг активной версии). Тай-брейк текущей версии на
    чтении (F4) — по `(loaded_at, id)`; `id` монотонен (append-only).

    Авторитетный дефолт реальной БД — SYSDATETIME() (DATETIME2, 100 нс), его
    ставит миграция 0002; грубый CURRENT_TIMESTAMP (~3.3 мс) рисковал бы ничьёй
    `max(loaded_at)`. Здесь server_default=func.now() — лишь кросс-диалектный
    fallback для create_all в тестах (принцип V: схему реальной БД владеет alembic).
    """

    __tablename__ = "load_batch"

    id: Mapped[int] = mapped_column(
        _bigint_identity(), primary_key=True, autoincrement=True
    )
    loaded_at: Mapped[datetime] = mapped_column(
        _loaded_at_type(), server_default=func.now(), nullable=False
    )
    loaded_by: Mapped[str] = mapped_column(Unicode(255), nullable=False)
    source_file: Mapped[str] = mapped_column(Unicode(400), nullable=False)
    param_year: Mapped[int] = mapped_column(Integer, nullable=False)
    param_plan_kind: Mapped[str] = mapped_column(Unicode(50), nullable=False)
    as_of: Mapped[date | None] = mapped_column(Date, nullable=True)
    row_count: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(Unicode(20), nullable=False)

    # --- трассируемость выхода к захвату (F8.1, MINOR к контракту регистра) ---------
    # Оба поля НЕОБЯЗАТЕЛЬНЫ и в F8.1 остаются незаполненными: заполнять их будет
    # программная запись выхода (этап 3 проекта-потребителя), опираться на них — ретенция
    # и пиннинг (F8.2, «версия под действующим результатом не удаляется»). Свойство
    # ЗАГРУЗКИ, а не строки: одна загрузка выводится из одного захвата, поэтому здесь,
    # а не 400 тыс. повторов в `plan_output_fact`.
    capture_id: Mapped[int | None] = mapped_column(
        _bigint_identity(),
        ForeignKey("capture_batch.capture_id", name="fk_load_batch_capture"),
        nullable=True,
    )
    # Версия сопоставления каналов в направления. Нужна потому, что `direction_code`
    # вычисляется ПРИ ЗАПИСИ выхода: без неё нельзя отличить «поменялись данные» от
    # «поменялось правило» — дефект не падает, он молча меняет числа.
    mapping_version: Mapped[str | None] = mapped_column(Unicode(50), nullable=True)

    # --- признак очистки строк версии (F10) -----------------------------------------
    # Момент, когда строки версии были удалены ИЛИ НАЧАЛИ УДАЛЯТЬСЯ. `NULL` = строки на месте.
    #
    # Отметка ставится ДО первой порции удаления, в одной транзакции с записью аудита
    # (`PlanBatchPurge`), поэтому инварианта «отметка выставлена ⇒ строк ноль» НЕТ, и это не
    # недосмотр: любой прерванный прогон его нарушил бы, а инвариант, который может оказаться
    # ложным в БД, хуже отсутствующего. Единственное корректное чтение отметки — «версия
    # НЕПОЛНА, строк не отдавать» (`planning.queries`): ошибаться нужно в сторону
    # «недоступно», а не «неполное как полное» (урок F8.2).
    #
    # Роль, которую у захвата играет `capture_batch.status = purging`, здесь исполняет сама
    # отметка. Второго признака нет намеренно: он дублировал бы первый и допускал рассинхрон.
    # `status` этой таблицы не трогается — он аудит исхода ЗАГРУЗКИ, а не жизненного цикла
    # строк, и точкой расширения под удаление (в отличие от `capture_batch.status`) не был.
    #
    # `row_count` при очистке НЕ обнуляется: это объявленное при загрузке число строк, а не
    # счётчик текущих. У очищенной версии `row_count = 420` и ноль строк в регистре — два
    # разных факта, а не рассинхрон.
    rows_purged_at: Mapped[datetime | None] = mapped_column(_loaded_at_type(), nullable=True)

    __table_args__ = (
        # Access-path пиннинга ретенции (F8.2): скан `WHERE capture_id IN (…)` без
        # индекса дорожает с ростом регистра — индекс миграцией 0015 (бэклог 021).
        Index("ix_load_batch_capture", "capture_id"),
    )


class PlanOutputFact(Base):
    """Регистр планов: меры по кортежу 6 измерений в версии загрузки.

    Натуральный ключ строки — кортеж 6 измерений В РАМКАХ версии (`load_batch_id`);
    физической UNIQUE на 6 измерений без версии нет (иначе повторная загрузка
    версии невозможна).

    F9.1 (контракт v1.2.0, MINOR): добавлено измерение `contract_type_code` и три меры
    (`revenue`, `margin`, `turnover_months`); обязательность `mass_g` СНЯТА — строка
    «Плана оборачиваемости» массы не несёт, а `mass_g = 0` для неё было бы тихой ложью
    (действующий инвариант: пустая ячейка ≠ строка с 0). Роль снятого `NOT NULL` берёт
    проверка «строка несёт РОВНО объявленные для её показателя меры»
    (`plan_indicator_measure`, `writer.build_write_payload`): ограничение не исчезло,
    оно стало точнее и живёт данными, а не константой в схеме.
    """

    __tablename__ = "plan_output_fact"

    id: Mapped[int] = mapped_column(
        _bigint_identity(), primary_key=True, autoincrement=True
    )
    period: Mapped[date] = mapped_column(Date, nullable=False)
    indicator_code: Mapped[str] = mapped_column(
        Unicode(50),
        ForeignKey("dict_plan_indicator.code", name="fk_plan_output_fact_indicator"),
        nullable=False,
    )
    plan_kind_code: Mapped[str] = mapped_column(
        Unicode(50),
        ForeignKey("dict_plan_kind.code", name="fk_plan_output_fact_plan_kind"),
        nullable=False,
    )
    direction_code: Mapped[str] = mapped_column(
        Unicode(50),
        ForeignKey("dict_plan_direction.code", name="fk_plan_output_fact_direction"),
        nullable=False,
    )
    analytic_group_code: Mapped[str] = mapped_column(
        Unicode(5),
        ForeignKey(
            "dict_analytic_group.code", name="fk_plan_output_fact_analytic_group"
        ),
        nullable=False,
    )
    # Шестое измерение (F9.1). DEFAULT в схеме — решение владельца: схема авторитетный
    # источник значения. Подстановку на записи путь записи всё равно делает ЯВНО и логирует
    # (иначе «дефолт применён» не отличить от «в файле честно было „С покупателем“»), а
    # совпадение константы кода с этим DEFAULT закрыто тестом.
    contract_type_code: Mapped[str] = mapped_column(
        Unicode(50),
        ForeignKey(
            "dict_plan_contract_type.code", name="fk_plan_output_fact_contract_type"
        ),
        server_default="С покупателем",
        nullable=False,
    )
    # --- меры (ресурсы). Все НЕОБЯЗАТЕЛЬНЫ: какие осмысленны, определяет показатель -------
    # Единицы: mass_g — грамм, revenue/margin — РУБЛЬ (валюта одна на контракт, в строках не
    # хранится), turnover_months — месяц. Все с 2 знаками.
    mass_g: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    # F11.1 (контракт v1.5.0, MINOR): пятая мера — заполняется только вместе с mass_g,
    # отдельно не грузится (действующее заключение F11, раздел 10.1); бэкфилла нет.
    mass_fine_g: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    revenue: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    margin: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    # 9 знаков хватает с запасом: оборачиваемость — месяцы (единицы, редко десятки),
    # а не деньги; отдельная точность вместо (18,2) названа контрактом осознанно.
    turnover_months: Mapped[Decimal | None] = mapped_column(Numeric(9, 2), nullable=True)
    load_batch_id: Mapped[int] = mapped_column(
        _bigint_identity(),
        ForeignKey("load_batch.id", name="fk_plan_output_fact_load_batch"),
        nullable=False,
    )

    __table_args__ = (
        # Идемпотентность версии: без дублей кортежа измерений внутри одной загрузки.
        # Имя сохранено от версии на 5 измерений: имена индексов контрактом не являются
        # (register-contract §1), а прежнее имя делает diff миграции читаемым — видно, что
        # ключ ЗАМЕНЁН, а не добавлен второй.
        UniqueConstraint(
            "load_batch_id",
            "period",
            "indicator_code",
            "plan_kind_code",
            "direction_code",
            "analytic_group_code",
            "contract_type_code",
            name="uq_plan_output_fact_version",
        ),
        # Выборка текущей версии (max(loaded_at) через join к load_batch).
        Index(
            "ix_plan_output_fact_dims",
            "period",
            "indicator_code",
            "plan_kind_code",
            "direction_code",
            "analytic_group_code",
            "contract_type_code",
            "load_batch_id",
        ),
        # Явный access-path FK/истории по версии — требование F2 (data-model §1).
        # Префикс uq-индекса технически покрывает чтение по load_batch_id, так что
        # индекс избыточен; оставлен намеренно, а стоимость на записи ничтожна:
        # путь записи — разовая пакетная загрузка, не OLTP (plan.md, Scale/Scope).
        Index("ix_plan_output_fact_load_batch", "load_batch_id"),
    )


class PlanBatchPurge(Base):
    """Прогон удаления версии планового регистра — свидетельство того, что удаление было (F10).

    Одна запись = один вызов эндпоинта, ВКЛЮЧАЯ сухой прогон и включая прогон, которому нечего
    удалять. Принцип III требует аудировать факт удаления; «смотрели предпросмотр и не стали» и
    «нечего было удалять» — тоже факты, и они отвечают на вопрос «кто трогал эту версию».

    Append-only: единственные `UPDATE` — закрытие `finished_at`/`rows_deleted` тем же прогоном.
    Записи не удаляются ничем.

    **Один уровень, а не пара «шапка + позиции»**, как `CapturePurgeRun`/`CapturePurgeItem`: там
    прогон применял ПОЛИТИКУ к множеству версий, и позиция была нужна на каждую затронутую. Здесь
    политики нет (одна версия за вызов, список решает человек), поэтому второй уровень был бы
    разделением без предмета.

    **FK на `load_batch.id` ЕСТЬ** — прямая противоположность `CapturePurgeItem.capture_id`, где
    внешнего ключа сознательно нет. Различие не в стиле, а в том, удаляется ли запись версии:

      - у захвата версия удаляется ЦЕЛИКОМ (явное удаление), и FK делал бы это невозможным —
        `DELETE FROM capture_batch` упёрся бы в ссылку из аудита;
      - здесь запись версии не удаляется НИКОГДА (метаданные сохраняются, включая случай нулевого
        числа строк), поэтому ровно то поведение, которое там было блокирующим, здесь —
        ЖЕЛАЕМОЕ: FK технически запрещает нарушить это требование задним числом.

    Наличие FK закреплено позитивной ассерцией в `tests/test_migration_0007_plan_purge.py` —
    иначе его снимут «по аналогии с захватом», не заметив, что причина там была обратной.

    **Характеристики версии здесь НЕ дублируются** (в отличие от `CapturePurgeItem`): файл, год,
    вид плана, `as_of`, `row_count`, автор и момент загрузки доступны `JOIN`-ом к `load_batch`
    всегда — именно потому, что версия жива. Копия была бы вторым источником истины о тех же
    полях. У захвата копирование было вынужденным: позиция журнала оставалась единственным следом
    исчезнувшей версии.

    **А вот числа последствия хранятся ЗНАЧЕНИЯМИ**, и это не противоречие предыдущему абзацу:
    они не характеристика версии, а состояние регистра НА МОМЕНТ РЕШЕНИЯ — по ним человек решал
    удалять. Пересчитать их потом невозможно: регистр другой, а удалённой версии в нём нет. Тот
    же довод, по которому `CapturePurgeRun` хранит применённые лимиты значениями, а не ссылкой на
    настройку сервиса.
    """

    __tablename__ = "plan_batch_purge"

    purge_id: Mapped[int] = mapped_column(
        _bigint_identity(), primary_key=True, autoincrement=True
    )
    #: Версия, о которой запись. С FK — см. докстринг класса.
    load_batch_id: Mapped[int] = mapped_column(
        _bigint_identity(),
        ForeignKey("load_batch.id", name="fk_plan_batch_purge_load_batch"),
        nullable=False,
    )
    #: `dry` — сухой прогон, ничего не удалено; `real` — реальное удаление.
    mode: Mapped[str] = mapped_column(Unicode(10), nullable=False)
    #: Из токена; клиент задать не может (принцип III, аудируемость).
    requested_by: Mapped[str] = mapped_column(Unicode(255), nullable=False)
    started_at: Mapped[datetime] = mapped_column(
        _loaded_at_type(), server_default=func.now(), nullable=False
    )
    #: NULL = прогон НЕ завершён (идёт либо прерван). Это единственное назначение поля.
    finished_at: Mapped[datetime | None] = mapped_column(_loaded_at_type(), nullable=True)
    #: Фактически применённый размер порции — значением, а не ссылкой на настройку сервиса.
    chunk_rows: Mapped[int] = mapped_column(Integer, nullable=False)

    # --- последствие удаления, посчитанное ДО удаления ---------------------------------
    #: Сколько строк версии подлежало удалению.
    rows_total: Mapped[int] = mapped_column(Integer, nullable=False)
    #: Сколько из них выигрывали правило «текущий план» — то есть их удаление НАБЛЮДАЕМО
    #: потребителем. Остальные (`rows_total - rows_in_current_plan`) перекрыты более новой
    #: версией и исчезают незаметно.
    rows_in_current_plan: Mapped[int] = mapped_column(Integer, nullable=False)
    #: Из предыдущего числа: сколько кортежей вернётся к более СТАРОЙ версии (значение изменится).
    tuples_reverting: Mapped[int] = mapped_column(Integer, nullable=False)
    #: Из того же числа: сколько кортежей исчезнет из плана совсем (нет ни в одной другой версии).
    #: Инвариант: `tuples_reverting + tuples_disappearing == rows_in_current_plan`.
    tuples_disappearing: Mapped[int] = mapped_column(Integer, nullable=False)

    #: ФАКТИЧЕСКИ удалено строк: 0 для сухого прогона; NULL до финализации; при прерывании
    #: меньше `rows_total`.
    rows_deleted: Mapped[int | None] = mapped_column(Integer, nullable=True)
    #: Истина — дочистка версии после прерванного прогона (отметка уже стояла, строки остались).
    #: `default`, а не `server_default`: значение всегда ставит сервис (он один знает, дочистка это
    #: или первый прогон), а дефолт на стороне СУБД нужен лишь миграции — для уже существующих
    #: строк, которых у новой таблицы нет. Так же, как `is_active` у справочников выше.
    resumed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    __table_args__ = (
        # Журнал читается вопросом «что происходило с версией N», а не сплошным сканом.
        Index("ix_plan_batch_purge_batch", "load_batch_id", "started_at"),
    )


# ---------------------------------------------------------------------------
# Регистр выборки — захват входных данных ФинПлана (F8.1).
#
# ОТДЕЛЬНЫЙ КОНТУР, а не расширение планового: конституция v1.2.0, принцип I
# требует узнаваемо разделять таблицы разных проектов (здесь — префикс `capture_`).
# Регистр ПРИНАДЛЕЖИТ ПОТРЕБИТЕЛЮ: сервис хранит и отдаёт строки, но бизнес-смысл
# их не проверяет — он определяется и версионируется владельцем данных.
# Смысл полей — `ФинПлан/docs/contracts/capture-register-v1.md` §4–5; физическая
# схема наша (specs/008-registr-zahvata-vyborki/data-model.md).
# ---------------------------------------------------------------------------


class CaptureBatch(Base):
    """Версия захвата — неизменяемый срез входных данных на один момент.

    Append-only. Единственное обновление после вставки — дозаполнение
    `unknown_group_codes` ВНУТРИ ТОЙ ЖЕ транзакции приёма: список известен лишь
    после разбора всех строк. Снаружи это по-прежнему «версия появилась целиком
    либо не появилась вовсе».

    Идемпотентность держит `UNIQUE(as_of, grain)`, а не тройка с отпечатком: на один
    момент и гранулярность может претендовать только одно содержимое, иначе это
    конфликт. С UNIQUE по тройке две попытки с РАЗНЫМИ отпечатками на один момент
    обе прошли бы, и 409 не возник бы никогда — то есть гарантия задачи потерялась бы.
    """

    __tablename__ = "capture_batch"

    #: Имя из контракта потребителя (§5): именно его записывает у себя задание и на
    #: него ссылается записанный план. Отсюда `load_batch.capture_id` без переименования.
    capture_id: Mapped[int] = mapped_column(
        _bigint_identity(), primary_key=True, autoincrement=True
    )
    as_of: Mapped[datetime] = mapped_column(_as_of_type(), nullable=False)
    grain: Mapped[str] = mapped_column(Unicode(10), nullable=False)
    #: Отпечаток содержимого от владельца данных. НЕПРОЗРАЧЕН: храним и сравниваем на
    #: равенство, не пересчитываем — иначе пришлось бы завести вторую реализацию его
    #: канонизации, а две реализации одного пути не проверяют друг друга, а расходятся.
    fingerprint: Mapped[str] = mapped_column(Unicode(64), nullable=False)
    #: Принимается из meta ТОЛЬКО после сверки с фактически вставленными строками.
    row_count: Mapped[int] = mapped_column(Integer, nullable=False)
    #: Разрядность с запасом: до 150 тыс. слагаемых NUMERIC(18,3).
    checksum_qty_pcs: Mapped[Decimal] = mapped_column(Numeric(28, 3), nullable=False)
    checksum_mass_g: Mapped[Decimal] = mapped_column(Numeric(28, 3), nullable=False)
    #: Масса в чистоте (F8.4). NULL — версия принята до расширения контракта (не ноль, не
    #: «чистого металла нет»); иначе — сумма построчных значений, включая заполненные нулями
    #: (см. ADR-0006 и research.md фичи 016).
    checksum_mass_fine_g: Mapped[Decimal | None] = mapped_column(Numeric(28, 3), nullable=True)
    #: Сумма рублей (F20): мера `cost_rub` объявлена только для зерна `sales`, поэтому у
    #: версий прочих зерн — NULL («мера не заявлена»), а не ноль. Шкала 2 знака — шкала
    #: меры; разрядность 28 — как у прочих контрольных сумм, до 150 тыс. слагаемых.
    checksum_cost_rub: Mapped[Decimal | None] = mapped_column(Numeric(28, 2), nullable=True)
    #: Де-факто всегда `accepted`: неуспешная публикация записи НЕ создаёт (критерий
    #: «после отказа — ноль записей» понимается буквально). Колонка — поле аудита,
    #: требуемое принципом III, и точка расширения под жизненный цикл версии (F8.2).
    status: Mapped[str] = mapped_column(Unicode(20), nullable=False)
    loaded_at: Mapped[datetime] = mapped_column(
        _loaded_at_type(), server_default=func.now(), nullable=False
    )
    loaded_by: Mapped[str] = mapped_column(Unicode(255), nullable=False)
    #: JSON-массив кодов аналитических групп, не найденных в зеркале. NULL — их не было.
    unknown_group_codes: Mapped[str | None] = mapped_column(_document_type(), nullable=True)
    #: Диагностика источников владельца КАК ПРИСЛАНА (§5 их контракта). Документом, а не
    #: колонками: состав метрик принадлежит владельцу и уточняется им, и раскладка полями
    #: связала бы нашу схему с их дорожной картой.
    source_diagnostics: Mapped[str | None] = mapped_column(_document_type(), nullable=True)

    # --- ретенция (F8.2) ---------------------------------------------------------------
    #: Момент, когда строки версии были удалены; NULL — строки на месте либо удаление не
    #: завершено. Ставится ПО ЗАВЕРШЕНИИ очистки: до этого он не наступил, а состояние
    #: «идёт очистка» несёт `status` (`purging`).
    #:
    #: Инвариант в одну сторону: `rows_purged_at IS NOT NULL` ⇒ строк версии нет.
    #: Обратное неверно и это безопасно: у версии в `purging` строк может уже не быть, а
    #: признак ещё не выставлен (прогон прервало между последней порцией и финализацией) —
    #: следующий прогон её дочистит, а чтение и так отдаёт пусто.
    rows_purged_at: Mapped[datetime | None] = mapped_column(
        _loaded_at_type(), nullable=True
    )

    __table_args__ = (
        # Несущая конструкция идемпотентности. Гонку двух параллельных публикаций
        # закрывает СУБД, а не порядок операций в коде.
        UniqueConstraint("as_of", "grain", name="uq_capture_batch_as_of_grain"),
        # «Последняя заданной гранулярности» — одна из двух обязательных операций
        # выбора версии (§8 контракта владельца). По возрастанию: MS SQL сканирует
        # индекс в обратную сторону без потерь, а выражение остаётся кросс-диалектным.
        Index("ix_capture_batch_grain_as_of", "grain", "as_of"),
        # F8.3, вариант A: цель составного внешнего ключа capture_row(capture_id, grain).
        # Тривиальна сама по себе (capture_id уже PK — пара автоматически уникальна), но
        # без неё СУБД не даст сослаться на пару колонок составным FK.
        UniqueConstraint("capture_id", "grain", name="uq_capture_batch_capture_id_grain"),
    )


class CaptureRow(Base):
    """Строка захвата. Принадлежит ровно одной версии и вне неё смысла не имеет.

    Одна форма на обе гранулярности (решение /speckit-clarify): поля `detail`
    необязательны и пусты у строк `summary`.

    **`grain` денормализован из версии (F8.3, вариант A)** — сознательное отступление от
    первоначального решения F8.1 «не дублировать». До F8.3 соответствие строки
    гранулярности версии держалось ИСКЛЮЧИТЕЛЬНО формой транспорта одного клиента
    (`csv_reader.COLUMNS_BY_GRAIN`), а не самой БД: второй писатель, ручной DML или ошибка
    в будущей раскладке колонок могли создать строку с чужой гранулярностью незамеченно.
    Копия защищена от рассинхрона КОНСТРУКЦИЕЙ, а не соглашением: составной внешний ключ
    `(capture_id, grain) → capture_batch(capture_id, grain)` не позволяет вставить строку,
    чей `grain` не совпадает с гранулярностью её версии-родителя. `CHECK` поверх этого
    отклоняет строку, чья форма (заполненность ссылочных колонок) не соответствует её
    `grain`. См. `docs/task-specs/f8-3-capture-nullability.review.md`, вариант A.

    FK на `dict_analytic_group` СОЗНАТЕЛЬНО НЕТ: захват неизменяем, а справочник
    изменяем, и связь обесценила бы старые захваты при переименовании или пометке
    удаления группы — то есть разрушила бы саму цель регистра (воспроизводимость).
    Строки самодостаточны, потому что рядом с кодом хранится наименование.
    """

    __tablename__ = "capture_row"

    capture_id: Mapped[int] = mapped_column(_bigint_identity(), primary_key=True)
    #: Порядковый номер строки в ОПУБЛИКОВАННОМ наборе, с 1. Без него постраничное
    #: чтение не имеет детерминированного порядка, а приёмка требует сравнения с
    #: отправленным набором ПОСТРОЧНО, а не как множества.
    row_no: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    #: Копия `capture_batch.grain` (F8.3). Тип обязан побайтово совпадать с родителем —
    #: составной FK требует совпадения типов колонок с обеих сторон.
    grain: Mapped[str] = mapped_column(Unicode(10), nullable=False)

    # --- поля обеих гранулярностей (контракт владельца §4.1) ------------------------
    #: Три колонки измерений nullable с F17: у `balances` этих измерений нет на
    #: гранулярности (контракт владельца §4.4) — там они NULL; у `summary`/`detail`
    #: заполняются парсером всегда, форму держит CHECK-инвариант (миграция 0011).
    period: Mapped[date] = mapped_column(Date, nullable=False)
    channel: Mapped[str | None] = mapped_column(Unicode(30), nullable=True)
    analytic_group_code: Mapped[str | None] = mapped_column(Unicode(5), nullable=True)
    analytic_group_name: Mapped[str | None] = mapped_column(Unicode(150), nullable=True)
    source_code: Mapped[str] = mapped_column(Unicode(20), nullable=False)
    contract_type_d: Mapped[bool] = mapped_column(Boolean, nullable=False)
    use_flag: Mapped[bool] = mapped_column(Boolean, nullable=False)
    qty_pcs: Mapped[Decimal] = mapped_column(Numeric(18, 3), nullable=False)
    mass_g: Mapped[Decimal] = mapped_column(Numeric(18, 3), nullable=False)
    #: Масса в чистоте (F8.4, контракт v1.1.0) — считает ФинПлан, приложение хранит и суммирует
    #: (ADR-0006). NULL означает «версия принята до расширения контракта» ИЛИ «чистота этой
    #: строки не была известна на момент публикации» — не то же самое, что ноль.
    mass_fine_g: Mapped[Decimal | None] = mapped_column(Numeric(18, 3), nullable=True)

    # --- только `balances` (контракт владельца §4.6, F17) ----------------------------
    # Пустые ссылки — сентинел 16 нулевых байт, как у detail-ссылок; NULL означает
    # «строка другого зерна» (колонок не существовало до F17 — то же правило, что у
    # mass_fine_g у версий до F8.4). `wh_type`/`wh_type_rest` — NULL допустим и у строк
    # balances: значение отсутствует по построению источника (`wh_type` — с F17.1, ТЗ §13).
    series_ref: Mapped[bytes | None] = mapped_column(_ref_type(), nullable=True)
    warehouse_ref: Mapped[bytes | None] = mapped_column(_ref_type(), nullable=True)
    warehouse_rest_ref: Mapped[bytes | None] = mapped_column(_ref_type(), nullable=True)
    wh_type: Mapped[str | None] = mapped_column(Unicode(30), nullable=True)
    wh_type_rest: Mapped[str | None] = mapped_column(Unicode(30), nullable=True)

    # --- только `sales` (F20, контракт владельца §4.7) --------------------------------
    # `contractor_ref` — собственная ссылка зерна: пустой контрагент передаётся СЕНТИНЕЛОМ
    # 16 нулевых байт (розница с анонимным покупателем, K5), NULL означает «строка другого
    # зерна» — то же правило, что у balances-блока. `dept_group` — NULL по построению
    # источника (ветки 2–4). `cost_rub` — NULL «мера не объявлена для строки» (K2), не ноль.
    contractor_ref: Mapped[bytes | None] = mapped_column(_ref_type(), nullable=True)
    dept_group: Mapped[str | None] = mapped_column(Unicode(30), nullable=True)
    cost_rub: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)

    # --- только `detail` (контракт владельца §4.2) ----------------------------------
    # Пустая ссылка приходит как 16 НУЛЕВЫХ БАЙТ, а не как отсутствие значения
    # (конвенция 1С): NULL здесь означает «строка суточной гранулярности, поля нет».
    request_ref: Mapped[bytes | None] = mapped_column(_ref_type(), nullable=True)
    request_name: Mapped[str | None] = mapped_column(Unicode(200), nullable=True)
    plan_ref: Mapped[bytes | None] = mapped_column(_ref_type(), nullable=True)
    plan_name: Mapped[str | None] = mapped_column(Unicode(200), nullable=True)
    cw_ref: Mapped[bytes | None] = mapped_column(_ref_type(), nullable=True)
    cw_name: Mapped[str | None] = mapped_column(Unicode(200), nullable=True)
    nomenclature_ref: Mapped[bytes | None] = mapped_column(_ref_type(), nullable=True)
    plan_type_name: Mapped[str | None] = mapped_column(Unicode(150), nullable=True)

    __table_args__ = (
        # Кластерный ключ (capture_id, row_no) — PK по умолчанию кластерный на MS SQL.
        # Даёт физическую локальность единственного реального доступа: «одна версия,
        # страницами, по порядку», и убирает IDENTITY с пути вставки 150 тыс. строк.
        # Фильтр по источнику при постраничном чтении (FR-019) — иначе каждый такой
        # запрос сканировал бы всю версию целиком.
        Index("ix_capture_row_source", "capture_id", "source_code", "row_no"),
        # F8.3, вариант A: составной FK ЗАМЕНЯЕТ одноколоночный fk_capture_row_batch —
        # он сам гарантирует существование capture_id в родителе (через совпадение пары),
        # а дополнительный одноколоночный FK дублировал бы ту же гарантию без пользы.
        ForeignKeyConstraint(
            ["capture_id", "grain"],
            ["capture_batch.capture_id", "capture_batch.grain"],
            name="fk_capture_row_batch_grain",
        ),
        # Форма строки обязана соответствовать её grain: у summary все четыре ссылки
        # пусты, у detail — все четыре заполнены. Наименования (request_name и т.д.)
        # СОЗНАТЕЛЬНО не входят — у них собственная, более слабая конвенция NULL
        # (постановка §4.4). WITH CHECK на MS SQL валидирует и уже лежащие строки.
        # F17.1: у balances `wh_type` больше НЕ обязателен — NULL по построению источника
        # (ТЗ соседей §13); текст синхронен миграции 0012 (тест сведения литералов).
        # F20: три новые колонки у строк ЧУЖИХ зерён — NULL (инвариант аддитивности),
        # у `sales` `contractor_ref` заполнен (сентинел 16 нулей допускается — это
        # значение, а не отсутствие), `dept_group`/`cost_rub` — NULL допустимы
        # (NULL-семантика источника); текст синхронен миграции 0017 тройной сверкой.
        CheckConstraint(
            "(grain = 'summary' AND request_ref IS NULL AND plan_ref IS NULL"
            " AND cw_ref IS NULL AND nomenclature_ref IS NULL"
            " AND contractor_ref IS NULL AND dept_group IS NULL AND cost_rub IS NULL)"
            " OR (grain = 'detail' AND request_ref IS NOT NULL AND plan_ref IS NOT NULL"
            " AND cw_ref IS NOT NULL AND nomenclature_ref IS NOT NULL"
            " AND contractor_ref IS NULL AND dept_group IS NULL AND cost_rub IS NULL)"
            " OR (grain = 'balances'"
            " AND channel IS NULL AND analytic_group_code IS NULL"
            " AND analytic_group_name IS NULL AND mass_fine_g IS NULL"
            " AND request_ref IS NULL AND request_name IS NULL AND plan_ref IS NULL"
            " AND plan_name IS NULL AND cw_ref IS NULL AND cw_name IS NULL"
            " AND plan_type_name IS NULL AND nomenclature_ref IS NOT NULL"
            " AND series_ref IS NOT NULL AND warehouse_ref IS NOT NULL"
            " AND warehouse_rest_ref IS NOT NULL"
            " AND contractor_ref IS NULL AND dept_group IS NULL AND cost_rub IS NULL)"
            " OR (grain = 'sales'"
            " AND request_ref IS NULL AND request_name IS NULL"
            " AND plan_ref IS NULL AND plan_name IS NULL"
            " AND cw_ref IS NULL AND cw_name IS NULL AND plan_type_name IS NULL"
            " AND warehouse_ref IS NULL AND warehouse_rest_ref IS NULL"
            " AND wh_type IS NULL AND wh_type_rest IS NULL AND mass_fine_g IS NULL"
            " AND contractor_ref IS NOT NULL"
            " AND nomenclature_ref IS NOT NULL AND series_ref IS NOT NULL)",
            name="ck_capture_row_grain_matches_references",
        ),
    )


class CapturePurgeRun(Base):
    """Прогон удаления в регистре захвата — свидетельство того, что удаление было (F8.2).

    Одна запись = один вызов точки входа, ВКЛЮЧАЯ сухой прогон и включая прогон, которому
    нечего удалять: журнал фиксирует прогоны, а не изменения. Принцип III конституции
    v1.2.0 требует, чтобы факт удаления аудировался, — «нечего было удалять» это тоже факт.

    Append-only. Записи не изменяются после финализации и не удаляются НИЧЕМ, включая
    явное удаление версии, о которой они свидетельствуют: иначе удаление версии стирало
    бы свидетельство о собственной ретенции.

    Лимиты хранятся ЗНАЧЕНИЯМИ, а не ссылкой на настройку сервиса. Лимит — настраиваемый
    параметр, и через полгода на вопрос «каким правилом сработал прогон в августе» должна
    отвечать сама запись; ссылка на текущее значение такого ответа не даёт.
    """

    __tablename__ = "capture_purge_run"

    run_id: Mapped[int] = mapped_column(
        _bigint_identity(), primary_key=True, autoincrement=True
    )
    #: `retention` — прогон по опубликованному правилу; `delete_version` — явное удаление
    #: одной версии целиком (осознанное отклонение от §9, см. контракт правила §2).
    operation: Mapped[str] = mapped_column(Unicode(20), nullable=False)
    #: `dry` — сухой прогон, ничего не удалено; `real` — реальное удаление.
    mode: Mapped[str] = mapped_column(Unicode(10), nullable=False)
    started_at: Mapped[datetime] = mapped_column(
        _loaded_at_type(), server_default=func.now(), nullable=False
    )
    #: NULL = прогон НЕ завершён (идёт либо прерван). Это единственное назначение поля:
    #: незакрытый прогон — то, по чему прерывание опознаётся задним числом.
    finished_at: Mapped[datetime | None] = mapped_column(_loaded_at_type(), nullable=True)
    #: Из токена; клиент задать не может (принцип III, аудируемость).
    requested_by: Mapped[str] = mapped_column(Unicode(255), nullable=False)
    #: Фактически применённые лимиты. NULL для `delete_version`: там правила нет, есть
    #: решение человека по конкретному идентификатору. `balances_limit` появился позже
    #: остальных (миграция 0014): NULL у прогонов до Ш6.2 — это «правило balances ещё
    #: не фиксировалось», а не «фиксировалось пустым». `sales_limit` — с миграции 0017
    #: (F20): NULL у прогонов до F20 — та же семантика «правило ещё не фиксировалось».
    summary_limit: Mapped[int | None] = mapped_column(Integer, nullable=True)
    detail_limit: Mapped[int | None] = mapped_column(Integer, nullable=True)
    balances_limit: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sales_limit: Mapped[int | None] = mapped_column(Integer, nullable=True)
    chunk_rows: Mapped[int] = mapped_column(Integer, nullable=False)
    #: Итоги. NULL до финализации — вместе с `finished_at`.
    versions_purged: Mapped[int | None] = mapped_column(Integer, nullable=True)
    versions_skipped: Mapped[int | None] = mapped_column(Integer, nullable=True)
    #: ФАКТИЧЕСКИ удалено строк, а не запланировано: при прерывании видно, сколько успели.
    rows_deleted: Mapped[int | None] = mapped_column(Integer, nullable=True)

    __table_args__ = (
        # Журнал читается «последние прогоны».
        Index("ix_capture_purge_run_started", "started_at"),
    )


class CapturePurgeItem(Base):
    """Позиция прогона на одну затронутую версию — и единственный след явно удалённой.

    По одной записи на каждую версию, попавшую в план прогона: очищенную, удалённую
    целиком, пропущенную по закреплённости и кандидата сухого прогона.

    Характеристики версии (`as_of`, `grain`, `fingerprint`, `row_count`, обе контрольные
    суммы) СОХРАНЯЮТСЯ здесь и пишутся в ПЕРВОЙ транзакции обработки версии, до удаления
    первой порции строк. Порядок принципиален: смерть процесса на середине не должна
    оставить разрушенную версию без свидетельства о том, что в ней было.

    FK на `capture_id` СОЗНАТЕЛЬНО НЕТ. Требование «аудит переживает удаление версии»
    несовместимо с внешним ключом ни в одном варианте:

      - FK без `ON DELETE` — `DELETE FROM capture_batch` упрётся в ссылку из аудита, и
        явное удаление версии станет невозможным;
      - `ON DELETE CASCADE` — аудит уничтожится вместе с версией, то есть произойдёт
        ровно то, что запрещено;
      - `ON DELETE SET NULL` — останется запись без идентификатора, о котором она
        свидетельствует, то есть бесполезная.

    Это то же решение, что отсутствие FK у `capture_row` на `dict_analytic_group`, но
    причина жёстче: там связь была вредна, здесь она делает требование неисполнимым.
    Целостность обеспечивается тем, что запись создаёт сервис в той же транзакции, что и
    изменение версии, — а не ссылкой.

    FK на `run_id` при этом ЕСТЬ: запись прогона не удаляется никогда.
    """

    __tablename__ = "capture_purge_item"

    run_id: Mapped[int] = mapped_column(
        _bigint_identity(),
        ForeignKey("capture_purge_run.run_id", name="fk_capture_purge_item_run"),
        primary_key=True,
    )
    #: Версия, о которой запись. БЕЗ FK — см. докстринг класса.
    capture_id: Mapped[int] = mapped_column(_bigint_identity(), primary_key=True)
    #: `candidate` (сухой прогон) / `rows_purged` / `version_deleted` / `skipped`.
    action: Mapped[str] = mapped_column(Unicode(20), nullable=False)
    #: Заполнено при `skipped`; сегодня единственное значение — `pinned`.
    skip_reason: Mapped[str | None] = mapped_column(Unicode(30), nullable=True)
    #: Сколько ссылок держат версию — загрузки плана и партии регистра входов
    #: (заполняется при `skipped`; источник различается в HTTP-отчёте 409).
    pinned_refs: Mapped[int | None] = mapped_column(Integer, nullable=True)
    #: Сколько строк версии лежало в регистре на момент отбора.
    rows_planned: Mapped[int] = mapped_column(Integer, nullable=False)
    #: Сколько удалено ФАКТИЧЕСКИ: 0 для `candidate` и `skipped`; при прерванном прогоне
    #: меньше `rows_planned`.
    rows_deleted: Mapped[int] = mapped_column(Integer, nullable=False)

    # --- сохранённые характеристики версии ---------------------------------------------
    as_of: Mapped[datetime] = mapped_column(_as_of_type(), nullable=False)
    grain: Mapped[str] = mapped_column(Unicode(10), nullable=False)
    fingerprint: Mapped[str] = mapped_column(Unicode(64), nullable=False)
    #: Объявленное число строк на момент публикации — не то же, что `rows_planned`.
    row_count: Mapped[int] = mapped_column(Integer, nullable=False)
    checksum_qty_pcs: Mapped[Decimal] = mapped_column(Numeric(28, 3), nullable=False)
    checksum_mass_g: Mapped[Decimal] = mapped_column(Numeric(28, 3), nullable=False)
    #: Снимок `capture_batch.checksum_mass_fine_g` на момент удаления (F8.4, ADR-0006,
    #: поправка 2). Построчной меры здесь НЕТ и не будет — таблица ведёт аудит по версии, а
    #: не по строке.
    checksum_mass_fine_g: Mapped[Decimal | None] = mapped_column(Numeric(28, 3), nullable=True)

    __table_args__ = (
        # «Что происходило с версией N» — ради этого вопроса аудит и разложен колонками,
        # а не документом.
        Index("ix_capture_purge_item_capture", "capture_id", "run_id"),
    )


# ---------------------------------------------------------------------------
# Регистр объявленных входов (Ш6.1, ADR-0005, фича 019) — редактируемые
# оператором величины, входящие в расчёт: заголовок версии + строки + аудит.
# Append-only: правка = новая версия; «действующая» версия определяется
# потребителем (max id / ссылкой расчёта), флага утверждения нет (FR-030).
# ---------------------------------------------------------------------------


class DeclaredInputBatch(Base):
    """Заголовок версии объявленных входов (append-only, образец `CaptureBatch`).

    Одна запись = одна партия правок оператора. Идемпотентность несёт `client_ref`
    (ключ отправки, UNIQUE): повтор того же ключа — идемпотентный ответ существующей
    версией; того же ключа с другим телом — конфликт 409, не тихая замена. Отпечаток
    содержимого ключом НЕ является: откат-повтор даёт то же содержимое при другой
    сделке, и естественный источник уникальности — только клиент (сеанс сохранения).
    """

    __tablename__ = "declared_input_batch"

    id: Mapped[int] = mapped_column(
        _bigint_identity(), primary_key=True, autoincrement=True
    )
    #: Ключ отправки (сеанс сохранения UI): идемпотентность write-пути.
    client_ref: Mapped[str] = mapped_column(Unicode(64), nullable=False)
    #: Число строк пачки; вставка — одним списочным INSERT в общей транзакции
    #: (all-or-nothing), поэтому записанное всегда равно отправленному составу.
    row_count: Mapped[int] = mapped_column(Integer, nullable=False)
    #: Де-факто всегда `accepted`: неуспешная публикация записи не создаёт. Поле аудита
    #: (принцип III) и точка расширения жизненного цикла.
    status: Mapped[str] = mapped_column(Unicode(20), nullable=False)
    loaded_at: Mapped[datetime] = mapped_column(
        _loaded_at_type(), server_default=func.now(), nullable=False
    )
    loaded_by: Mapped[str] = mapped_column(Unicode(255), nullable=False)

    # 032/П.1: метка формирования — пара (базис, слепок). Обе колонки nullable:
    # NULL = «контекст не фиксировался» (пачки до 032), не «формирование без
    # базиса»; такие пачки не показываются в scoped-выдаче снимка — только аудит
    # (032/П.5). Запись меток — только ПАРОЙ (обе или ни одной, проверка на
    # приёме); существование ссылок проверяет write-путь (load_load_batch/
    # load_capture → 422), FK в миграции не заводился ради переносимости ALTER
    # (SQLite не умеет ADD CONSTRAINT) — проверка дублирует БД только на приёме.
    #: Выбранный план-базис (единая ссылка на load_batch; у экранной записи
    #: версии — её же load_batch).
    basis_batch_id: Mapped[int | None] = mapped_column(
        _bigint_identity(), nullable=True
    )
    #: Слепок экрана в момент записи (capture_id snapshot).
    capture_id: Mapped[int | None] = mapped_column(
        _bigint_identity(), nullable=True
    )

    __table_args__ = (
        UniqueConstraint("client_ref", name="uq_declared_input_batch_client_ref"),
        Index("ix_declared_input_batch_loaded_at", "loaded_at"),
    )


class DeclaredInputRow(Base):
    """Строка объявленного входа: согласованный АБСОЛЮТ на полном ключе (immutable).

    Полный ключ = `period × request_period × direction × analytic_group` В РАМКАХ версии.
    Вторая ось Р-8 (`request_period` — период ПОЛУЧЕНИЯ заявки против периода выпуска
    `period`) входит в уникальность: иначе перенос (оси различны) не отличим от
    корректировки остатка (оси равны) — это единственное прочтение, при котором оба
    механизма живут на одном регистре (Р-1) без коллизии. Новых СПРАВОЧНЫХ измерений
    нет: направление и группа — те же, что у плана выпуска (Р-8).

    Хранится АБСОЛЮТ согласованного (Р-5): дельта — производная чтения; итоговое число
    плана не хранится (Р-4). Обе ссылки Р-3 — здесь и ТОЛЬКО здесь: `load_batch` базис
    не дублирует (решение владельца 2026-11-17 по F18).
    """

    __tablename__ = "declared_input_row"

    #: FK-часть кластерного PK `(batch_id, row_no)` — по образцу `CaptureRow`: локальность
    #: «одна версия постранично по порядку» и детерминированная пагинация чтения.
    batch_id: Mapped[int] = mapped_column(
        _bigint_identity(),
        ForeignKey("declared_input_batch.id", name="fk_declared_input_row_batch"),
        primary_key=True,
        autoincrement=False,
    )
    #: Порядковый номер в ОПУБЛИКОВАННОЙ пачке, с 1.
    row_no: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    #: Период ВЫПУСКА (первый день месяца — валидация приёма, не CHECK).
    period: Mapped[date] = mapped_column(Date, nullable=False)
    #: Вторая ось Р-8: период ПОЛУЧЕНИЯ заявки. NOT NULL всегда: ось явная, «неартикулированной
    #: в коде она не остаётся»; равенство `period` — корректировка, различие — перенос.
    request_period: Mapped[date] = mapped_column(Date, nullable=False)
    direction_code: Mapped[str] = mapped_column(
        Unicode(50),
        ForeignKey("dict_plan_direction.code", name="fk_declared_input_row_direction"),
        nullable=False,
    )
    analytic_group_code: Mapped[str] = mapped_column(
        Unicode(5),
        ForeignKey(
            "dict_analytic_group.code", name="fk_declared_input_row_analytic_group"
        ),
        nullable=False,
    )
    #: АБСОЛЮТ согласованного, грамм, 3 знака — шкала мер захвата (не план-выпуск с его
    #: 2 знаками): вход и захват описывают одно число одинаково. 0 = «пустой остаток»
    #: (легален); NULL нет — NULL ≠ 0 живёт в аудите (`old_mass_g`).
    mass_g: Mapped[Decimal] = mapped_column(Numeric(18, 3), nullable=False)
    #: Р-1: `manual` — согласовано человеком; `calculated` — точка расширения (Ш6.1
    #: пишет только `manual`).
    origin: Mapped[str] = mapped_column(Unicode(10), nullable=False)
    #: Р-3 (1/2): слепок витрины факта заявок ЦЕЛИКОМ (какой grain — данные витрины).
    capture_id: Mapped[int] = mapped_column(
        _bigint_identity(),
        ForeignKey("capture_batch.capture_id", name="fk_declared_input_row_capture"),
        nullable=False,
    )
    #: Р-3 (2/2): версия плана-базиса, от которой считался расчётный остаток.
    load_batch_id: Mapped[int] = mapped_column(
        _bigint_identity(),
        ForeignKey("load_batch.id", name="fk_declared_input_row_load_batch"),
        nullable=False,
    )

    __table_args__ = (
        # Нет дублей полного ключа в версии (вторая ось — часть различия строк).
        UniqueConstraint(
            "batch_id",
            "period",
            "request_period",
            "direction_code",
            "analytic_group_code",
            name="uq_declared_input_row_key",
        ),
        # Access-path действующего значения и чтения по кортежу: max(batch_id) по
        # полному ключу — единственный горячий путь чтения (current_value).
        Index(
            "ix_declared_input_row_key",
            "period",
            "request_period",
            "direction_code",
            "analytic_group_code",
            "batch_id",
        ),
        # Явный путь истории по версии — по образцу ix_plan_output_fact_load_batch.
        Index("ix_declared_input_row_batch", "batch_id"),
        # Access-path пиннинга ретенции (F8.2): скан `WHERE capture_id IN (…)` по
        # append-only регистру — индекс миграцией 0015 (бэклог 021).
        Index("ix_declared_input_row_capture", "capture_id"),
        # Знак (030/П.2 → 033/П.6): корректировка (period==request_period) — любой
        # знак, 0 = отмена (дельта аддитивна в ЕщеЗаяв = ПП − ЗУ + КМ); перенос
        # (иная вторая ось) — ЗНАКОВАЯ величина (минус = обратный перенос
        # X+1 → X), 0 запрещён. Миграция 0023 (головной владелец инварианта).
        CheckConstraint(
            "(period = request_period) OR (mass_g <> 0)",
            name="ck_declared_input_row_mass_signed",
        ),
        CheckConstraint(
            "origin IN ('manual', 'calculated')", name="ck_declared_input_row_origin"
        ),
    )


class DeclaredInputAudit(Base):
    """Аудит правки — самодостаточное свидетельство (Р-7), переживает всё.

    Одна запись = одна строка-правка. Согласование живёт ВНЕ системы (решение
    владельца), поэтому запись несёт ССЫЛКУ на внешнее основание (`external_ref`:
    письмо/чат/документ), а не делает вид, что основание внутри. `old_mass_g`
    вычисляет СЕРВЕР до вставки (`current_value`); NULL = «правки не было» (первая
    правка ключа) — не ноль. Кто/когда — снимками из версии: аудит читается без
    join-ов и остаётся валиден при любом будущем жизненном цикле заголовка.

    `reverts_batch_id` БЕЗ FK (паттерн `CapturePurgeItem.capture_id`): аудит —
    свидетельство, связей со строками не тянет.
    """

    __tablename__ = "declared_input_audit"

    id: Mapped[int] = mapped_column(
        _bigint_identity(), primary_key=True, autoincrement=True
    )
    batch_id: Mapped[int] = mapped_column(
        _bigint_identity(),
        ForeignKey("declared_input_batch.id", name="fk_declared_input_audit_batch"),
        nullable=False,
    )
    # --- снимок полного ключа правки ----------------------------------------------------
    period: Mapped[date] = mapped_column(Date, nullable=False)
    request_period: Mapped[date] = mapped_column(Date, nullable=False)
    direction_code: Mapped[str] = mapped_column(Unicode(50), nullable=False)
    analytic_group_code: Mapped[str] = mapped_column(Unicode(5), nullable=False)
    #: NULL — правки не было (первая); NULL ≠ 0: ноль — согласованный «пустой остаток».
    old_mass_g: Mapped[Decimal | None] = mapped_column(Numeric(18, 3), nullable=True)
    #: = строке версии (снимок на момент правки).
    new_mass_g: Mapped[Decimal] = mapped_column(Numeric(18, 3), nullable=False)
    #: Р-7: ссылка на ВНЕШНЕЕ согласование.
    external_ref: Mapped[str] = mapped_column(Unicode(400), nullable=False)
    #: Откат: версия, чья правка возвращается. NULL у обычной правки.
    reverts_batch_id: Mapped[int | None] = mapped_column(_bigint_identity(), nullable=True)
    loaded_at: Mapped[datetime] = mapped_column(
        _loaded_at_type(), server_default=func.now(), nullable=False
    )
    loaded_by: Mapped[str] = mapped_column(Unicode(255), nullable=False)

    __table_args__ = (
        # Цепочка правок по полному ключу — главный запрос разбора расхождений
        # («почему план 1,5» — Р-4): чтение отдаёт свежими первыми (по убыванию id —
        # он монотонен вместе с версией).
        Index(
            "ix_declared_input_audit_key",
            "period",
            "request_period",
            "direction_code",
            "analytic_group_code",
            "batch_id",
        ),
        Index("ix_declared_input_audit_batch", "batch_id"),
    )


# ---------------------------------------------------------------------------
# Версия плана из экрана (Э2-2, фича 027, ФД 023 §8) — заголовок записи
# «Сохранить» + набор входов версии + снимок сверки балансов.
#
# Схемное решение: НЕ расширение `load_batch`, а отдельная таблица. `load_batch`
# — журнал ЗАГРУЗОК (файловых: `source_file`, `status` — аудит исхода загрузки,
# докстринг прямо запрещает вторую роль для `status`); экранная запись создаёт
# `load_batch`-строку с сентинелом источника, а семантику версии (статус
# «черновик»/«согласованный», identity цепочки, комментарий, ключ отправки)
# несёт `plan_version`. UNIQUE(load_batch_id) — один заголовок на версию строк.
# ---------------------------------------------------------------------------


class PlanVersion(Base):
    """Заголовок версии плана, записанной из экрана (ФД 023 §8).

    Одна запись = одно «Сохранить» экрана. Строки версии — обычный
    `plan_output_fact` (две части: план заказов — реальные коды направлений;
    план выпуска — сентинел «Итого») через `load_batch_id`; регистр, ретенция и
    пиннинг не различают экранную и файловую версию.

    `client_ref` UNIQUE — ключ отправки (идемпотентность, симметрично
    `declared_input_batch`): повтор того же тела — идемпотентный ответ; тот же
    ключ с другим телом — 409, не тихая замена.

    `plan_identity` — цепочка версий одного плана (П.3): запись с переданным
    identity — корректировка (новая версия того же плана), без identity — новый
    план, и сервер генерирует её сам: списки версий группируются по identity, а
    NULL-цепочка означала бы «план без плана». Ссылки операндов: `capture_id`
    слепок-основа (F18, тот же capture_id, что у `load_batch` версии),
    `basis_batch_id` — базис (NULL — ГФП-фолбэк «План прошлый»).

    `status` — жизненный цикл ВЕРСИИ (действие «Согласовать», ФД §8), не
    аудита загрузки: `draft` пишется «Сохранить», `agreed` — переводом.
    """

    __tablename__ = "plan_version"

    id: Mapped[int] = mapped_column(
        _bigint_identity(), primary_key=True, autoincrement=True
    )
    #: Строки версии (две части) — через обычный `load_batch`/`plan_output_fact`.
    load_batch_id: Mapped[int] = mapped_column(
        _bigint_identity(),
        ForeignKey("load_batch.id", name="fk_plan_version_load_batch"),
        nullable=False,
    )
    #: Ключ отправки (сеанс сохранения UI): идемпотентность write-пути.
    client_ref: Mapped[str] = mapped_column(Unicode(64), nullable=False)
    #: Слепок-основа (F18): тот же capture_id, что у `load_batch` этой версии.
    capture_id: Mapped[int] = mapped_column(
        _bigint_identity(),
        ForeignKey("capture_batch.capture_id", name="fk_plan_version_capture"),
        nullable=False,
    )
    #: Базис версии (NULL — «План прошлый» от годового фолбэка, В6) — ЭТАЛОН
    #: сравнения (034: выбирается руками, «Изм от» — от него; НЕ основа записи).
    basis_batch_id: Mapped[int | None] = mapped_column(
        _bigint_identity(),
        ForeignKey("load_batch.id", name="fk_plan_version_basis"),
        nullable=True,
    )
    #: Родитель записи (034, миграция 0021): «поверх чего пишем» — версия оси,
    #: которую охраняет stale-409 (check_fresh_load_batch). Техническая ссылка,
    #: в UI не показывается. Экранные записи несут всегда; NULL — запись без
    #: stale-защиты оси (файловые версии заголовка не имеют). FK нет (канон
    #: миграции 0020: валидация существования — на приёме, 422 поимённо).
    parent_batch_id: Mapped[int | None] = mapped_column(
        _bigint_identity(),
        nullable=True,
    )
    #: Цепочка версий одного плана; генерируется сервером, если не передана.
    plan_identity: Mapped[str] = mapped_column(Unicode(64), nullable=False)
    status: Mapped[str] = mapped_column(Unicode(20), nullable=False)
    #: Комментарий версии — «что за версия», показывается в селекте базиса (ФД §8).
    comment: Mapped[str | None] = mapped_column(Unicode(500), nullable=True)
    #: Автор записи — из токена (принцип III), клиент задать не может.
    created_by: Mapped[str] = mapped_column(Unicode(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        _loaded_at_type(), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        UniqueConstraint("load_batch_id", name="uq_plan_version_load_batch"),
        UniqueConstraint("client_ref", name="uq_plan_version_client_ref"),
        # Список слепков витрины несёт счётчик планов слепка (П.5).
        Index("ix_plan_version_capture", "capture_id"),
        # Группировка списка версий по цепочке (П.3).
        Index("ix_plan_version_identity", "plan_identity"),
        CheckConstraint("status IN ('draft', 'agreed')", name="ck_plan_version_status"),
    )


class PlanVersionInput(Base):
    """Набор входов версии — операнды-батчи declared-регистра (ФД §8).

    Воспроизведение версии = слепок-основа + выбранный базис + ВЕРСИОНИРОВАННЫЙ
    набор входов (решение владельца по ФД §5): список батчей, строки которых
    образуют действующие корректировки/переносы расчёта версии. Свёртка берёт
    строки только этих батчей (max(batch_id) по полному ключу внутри набора) —
    версия фиксирует, какие входы в неё входят, а не «что было current в момент».

    PK без отдельного position: список — множество ссылок; порядок свёртки —
    по id батча, порядок вставки семантики не несёт.
    """

    __tablename__ = "plan_version_input"

    version_id: Mapped[int] = mapped_column(
        _bigint_identity(),
        ForeignKey("plan_version.id", name="fk_plan_version_input_version"),
        primary_key=True,
        autoincrement=False,
    )
    declared_batch_id: Mapped[int] = mapped_column(
        _bigint_identity(),
        ForeignKey("declared_input_batch.id", name="fk_plan_version_input_batch"),
        primary_key=True,
        autoincrement=False,
    )


class PlanBalanceSnapshot(Base):
    """Снимок сверки балансов при записи версии (ФД §4 «Контроль», П.4).

    Служебная таблица без UI: Δ каждого баланса месяц-к-месяцу по золото-группам
    (В4) — по-групповое разложение панели «Контроль балансов». Строки — месяцы
    со 2-го окна: у первого месяца Δ нет (нет предыдущего в окне), писать ноль
    значило бы «совпадает», а не «не считалось». Сумма Δ по группам месяца = Δ
    баланса месяца.

    `disposition_status` — состояние РАЗБОРА расхождения (автоматизации нет,
    ФД §9.4): `open` пишется при записи, `resolved` — будущей ручной правкой.
    Снимок — контрольный след (решение 01.12: не источник пересчёта).
    """

    __tablename__ = "plan_balance_snapshot"

    version_id: Mapped[int] = mapped_column(
        _bigint_identity(),
        ForeignKey("plan_version.id", name="fk_plan_balance_snapshot_version"),
        primary_key=True,
        autoincrement=False,
    )
    period: Mapped[date] = mapped_column(Date, primary_key=True, autoincrement=False)
    analytic_group_code: Mapped[str] = mapped_column(
        Unicode(5),
        ForeignKey("dict_analytic_group.code", name="fk_plan_balance_snapshot_group"),
        primary_key=True,
        autoincrement=False,
    )
    #: Δ «Заказы» группы месяц-к-месяцу: Δ Σ ПланНовый.
    delta_orders: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    #: Δ «Выпуск» группы: Δ Σ ПлановыйВыпуск.
    delta_output: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    #: Расхождение = ΔЗаказы − ΔВыпуск (панель «Контроль балансов»).
    divergence: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    disposition_status: Mapped[str] = mapped_column(Unicode(20), nullable=False)

    __table_args__ = (
        CheckConstraint(
            "disposition_status IN ('open', 'resolved')",
            name="ck_plan_balance_snapshot_status",
        ),
    )

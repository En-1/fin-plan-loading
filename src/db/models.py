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
    Date,
    DateTime,
    ForeignKey,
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
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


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


class PlanOutputFact(Base):
    """Регистр «План выпуска»: масса по кортежу 5 измерений в версии загрузки.

    Натуральный ключ строки — кортеж 5 измерений В РАМКАХ версии (`load_batch_id`);
    физической UNIQUE на 5 измерений без версии нет (иначе повторная загрузка
    версии невозможна). Ресурс этапа 1 — только `mass_g`; схема расширяема
    добавлением столбцов-мер (MINOR по контракту).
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
    mass_g: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    load_batch_id: Mapped[int] = mapped_column(
        _bigint_identity(),
        ForeignKey("load_batch.id", name="fk_plan_output_fact_load_batch"),
        nullable=False,
    )

    __table_args__ = (
        # Идемпотентность версии: без дублей кортежа измерений внутри одной загрузки.
        UniqueConstraint(
            "load_batch_id",
            "period",
            "indicator_code",
            "plan_kind_code",
            "direction_code",
            "analytic_group_code",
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
            "load_batch_id",
        ),
        # Явный access-path FK/истории по версии — требование F2 (data-model §1).
        # Префикс uq-индекса технически покрывает чтение по load_batch_id, так что
        # индекс избыточен; оставлен намеренно, а стоимость на записи ничтожна:
        # путь записи — разовая пакетная загрузка, не OLTP (plan.md, Scale/Scope).
        Index("ix_plan_output_fact_load_batch", "load_batch_id"),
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

    __table_args__ = (
        # Несущая конструкция идемпотентности. Гонку двух параллельных публикаций
        # закрывает СУБД, а не порядок операций в коде.
        UniqueConstraint("as_of", "grain", name="uq_capture_batch_as_of_grain"),
        # «Последняя заданной гранулярности» — одна из двух обязательных операций
        # выбора версии (§8 контракта владельца). По возрастанию: MS SQL сканирует
        # индекс в обратную сторону без потерь, а выражение остаётся кросс-диалектным.
        Index("ix_capture_batch_grain_as_of", "grain", "as_of"),
    )


class CaptureRow(Base):
    """Строка захвата. Принадлежит ровно одной версии и вне неё смысла не имеет.

    Одна форма на обе гранулярности (решение /speckit-clarify): поля `detail`
    необязательны и пусты у строк `summary`. `grain` в строке НЕ дублируется — он
    однозначно определяется версией, а 150 тыс. копий значения дали бы только
    возможность рассинхрона.

    FK на `dict_analytic_group` СОЗНАТЕЛЬНО НЕТ: захват неизменяем, а справочник
    изменяем, и связь обесценила бы старые захваты при переименовании или пометке
    удаления группы — то есть разрушила бы саму цель регистра (воспроизводимость).
    Строки самодостаточны, потому что рядом с кодом хранится наименование.
    """

    __tablename__ = "capture_row"

    capture_id: Mapped[int] = mapped_column(
        _bigint_identity(),
        ForeignKey("capture_batch.capture_id", name="fk_capture_row_batch"),
        primary_key=True,
    )
    #: Порядковый номер строки в ОПУБЛИКОВАННОМ наборе, с 1. Без него постраничное
    #: чтение не имеет детерминированного порядка, а приёмка требует сравнения с
    #: отправленным набором ПОСТРОЧНО, а не как множества.
    row_no: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)

    # --- поля обеих гранулярностей (контракт владельца §4.1) ------------------------
    period: Mapped[date] = mapped_column(Date, nullable=False)
    channel: Mapped[str] = mapped_column(Unicode(30), nullable=False)
    analytic_group_code: Mapped[str] = mapped_column(Unicode(5), nullable=False)
    analytic_group_name: Mapped[str] = mapped_column(Unicode(150), nullable=False)
    source_code: Mapped[str] = mapped_column(Unicode(20), nullable=False)
    contract_type_d: Mapped[bool] = mapped_column(Boolean, nullable=False)
    use_flag: Mapped[bool] = mapped_column(Boolean, nullable=False)
    qty_pcs: Mapped[Decimal] = mapped_column(Numeric(18, 3), nullable=False)
    mass_g: Mapped[Decimal] = mapped_column(Numeric(18, 3), nullable=False)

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
    )

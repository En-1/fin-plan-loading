"""Серверная свёртка витрины «План выпуска» — порт фронтовых формул (окно 027, REQ-1/REQ-8).

Точный порт `web/src/plan/formulas.ts` (`computeAll`) на `Decimal`: запись версии из экрана
(Э2-2) считает итог СЕРВЕРОМ от операндов — числа фронта не принимаются (бриф П.1), но
записанное обязано совпадать с предпросмотром витрины, поэтому обе стороны делят одну
формулу. Совпадение держится тестом паритета на ОБЩИХ фикстурах
(`tests/golden/screen_rollup_fixture.json` + `tests/test_planning_formulas_golden.py` +
`web/src/plan/rollupParity.test.ts`).

Вход — нормализованные операнды (`ScreenOperands`): суммы фактов слепка, «План прошлый»
(базис или годовой фолбэк), действующие declared-входы, замки месяца и месяц отнесения
остатков. Модуль ЧИСТЫЙ: без БД, без времени, без HTTP — сборкой операндов из БД занят
`app.planning.screen_version`, транспортом — `app.routers.plan_versions`.

Дисциплина чисел прототипа: каждое вычисленное значение квантуется к 2 знакам (`r2`) —
эталон смоука 023. `r2` — точный порт `Math.round(x*100)/100` (floor(x+0.5), НЕ
«half-away-from-zero»): на отрицательных полушах они расходятся, а формулы честно несут
отрицательные ЕщеЗаяв (перезаказ, ФД §4).

Отличия от фронтового вычисления — только ПРЕДСТАВЛЕНИЕ, не арифметика: направления — КОДЫ
справочника (не имена витрины), «ЗаяНеСогл»/«Годовой ФП» витрины записи не нужны (справочные
показатели, в формулы не входят).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_FLOOR, Decimal

#: Квантование к 2 знакам — порт `Math.round(x * 100) / 100`: `Math.round` это
#: `floor(x + 0.5)`, что на отрицательных значениях отличается от ROUND_HALF_UP.
_CENT = Decimal("0.01")
_HALF = Decimal("0.5")


def r2(x: Decimal) -> Decimal:
    """Квантование к 2 знакам (граммы витрины) — порт TS `r2` (см. докстринг модуля)."""
    scaled = x * 100 + _HALF
    return (scaled.to_integral_value(rounding=ROUND_FLOOR) / 100).quantize(_CENT)


ZERO = r2(Decimal(0))


# ─── Вход: нормализованные операнды (снимок + действующие входы + срез) ──────────────


@dataclass(frozen=True, slots=True)
class OrdersMonthOperands:
    """Операнды месяца строки заказов: NULL — операнда нет («—», в формуле 0)."""

    plan_prev: Decimal | None
    zaya_utv: Decimal | None
    ost: Decimal | None

    @property
    def has_any(self) -> bool:
        """Хоть один операнд месяца есть — месяц строки попадает в запись версии."""
        return self.plan_prev is not None or self.zaya_utv is not None or self.ost is not None


@dataclass(frozen=True, slots=True)
class OrdersRowOperands:
    """Строка заказов: направление (код справочника) × группа × операнды по месяцам."""

    direction: str
    group: str
    months: dict[date, OrdersMonthOperands]


@dataclass(frozen=True, slots=True)
class GroupMonthOperands:
    zap: Decimal | None
    brak: Decimal | None

    @property
    def has_any(self) -> bool:
        return self.zap is not None or self.brak is not None


@dataclass(frozen=True, slots=True)
class GroupOperands:
    group: str
    months: dict[date, GroupMonthOperands]


@dataclass(frozen=True, slots=True)
class ManualCorrection:
    """Действующая корректировка: абсолют, граммы (оси равны)."""

    direction: str
    group: str
    month: date
    value: Decimal


@dataclass(frozen=True, slots=True)
class ManualTransfer:
    """Действующий перенос: итог-абсолют (в from −M, в to +M — конвенция §5)."""

    group: str
    from_month: date
    to_month: date
    mass: Decimal


@dataclass(frozen=True, slots=True)
class ScreenOperands:
    """Полный вход свёртки: операнды + ручной срез (замки, отнесение, золото-группы)."""

    months: tuple[date, ...]
    rows: tuple[OrdersRowOperands, ...]
    groups: tuple[GroupOperands, ...]
    corrections: tuple[ManualCorrection, ...] = ()
    transfers: tuple[ManualTransfer, ...] = ()
    #: true = месяц ОТКРЫТ (канон замков окна 026); длина обязна равняться месяцам.
    locks: tuple[bool, ...] = ()
    #: Месяц отнесения остатков (В2): вся сумма входит в pv только этого месяца.
    ost_assign: date | None = None
    #: Золото-группы (В4): балансы и Δ — только они. Пусто — все группы (фикстуры).
    gold: frozenset[str] = field(default_factory=frozenset)


# ─── Выход: расчёт витрины ───────────────────────────────────────────────────────────


@dataclass(frozen=True, slots=True)
class RowMonthCalc:
    """Расчёт месяца строки заказов (для записи несёт только операнды формул)."""

    #: ЕщеЗаяв: закрытый 0; первый открытый M1 — формула M0+M1; прочие — pp−zu+km.
    ez: Decimal
    #: План новый = ЗаяУтв + ЕщеЗаяв (баланс «Заказы»).
    pn: Decimal
    #: Хоть один операнд месяца есть — месяц попадает в запись (NULL ≠ 0: пустого
    #: месяца строка не несёт, как пустая ячейка файла).
    has_operands: bool


@dataclass(frozen=True, slots=True)
class GroupMonthCalc:
    """Расчёт месяца группы (план выпуска)."""

    ez: Decimal
    pn: Decimal
    #: C(X) = ПереносВ − ПереносИз (знаковая клетка переноса).
    tr: Decimal
    #: Остатки, входящие в выпуск ЭТОГО месяца (месяц отнесения, В2).
    ost_in: Decimal
    #: Остатки группы — единая сумма за весь слепок (В9); None — ни у одной строки нет.
    ost_total: Decimal | None
    #: Плановый выпуск = (Запущено − Брак) + Остатки(отнесения) + ЕщеЗаяв + C(X).
    pv: Decimal
    has_operands: bool


@dataclass(frozen=True, slots=True)
class BalanceMonth:
    """Балансы месяца (золото-группы, В4): Δ — месяц-к-месяцу, первый месяц — None."""

    month: date
    #: Баланс «Заказы» = Σ ПланНовый (золото).
    b1: Decimal
    #: Баланс «Выпуск» = Σ ПлановыйВыпуск (золото) — по построению = Σ pv.
    b2: Decimal
    d1: Decimal | None
    d2: Decimal | None
    div: Decimal | None


@dataclass(frozen=True, slots=True)
class ScreenRollup:
    row_calc: dict[tuple[str, str], list[RowMonthCalc]]
    group_calc: dict[str, list[GroupMonthCalc]]
    balances: list[BalanceMonth]


def first_open_idx(locks: tuple[bool, ...]) -> int:
    """Индекс первого открытого месяца (M1); −1 — открытых нет."""
    for i, is_open in enumerate(locks):
        if is_open:
            return i
    return -1


def correction_value(
    corrections: tuple[ManualCorrection, ...], direction: str, group: str, month: date
) -> Decimal | None:
    """Действующая корректировка ключа: последняя в списке (входы — max(batch_id))."""
    found: Decimal | None = None
    for item in corrections:
        if item.direction == direction and item.group == group and item.month == month:
            found = item.value
    return found


def transfer_cell(
    group: str, month: date, transfers: tuple[ManualTransfer, ...]
) -> Decimal:
    """Знаковая клетка переноса C(X) = ПереносВ(X) − ПереносИз(X)."""
    total = Decimal(0)
    for item in transfers:
        if item.group != group:
            continue
        if item.to_month == month:
            total += item.mass
        if item.from_month == month:
            total -= item.mass
    return r2(total)


def _ez_at(
    row: OrdersRowOperands,
    months: tuple[date, ...],
    mi: int,
    locks: tuple[bool, ...],
    fo: int,
    km: Decimal,
) -> Decimal:
    """ЕщеЗаяв(X) — ФД §4 (см. докстринг `RowMonthCalc`): NULL-операнд даёт 0.

    Отрицательное — честно, без клиппинга (перезаказ).
    """
    if not locks[mi]:
        return ZERO
    cur = row.months.get(months[mi])
    pp = (cur.plan_prev if cur else None) or Decimal(0)
    zu = (cur.zaya_utv if cur else None) or Decimal(0)
    if fo == mi and mi > 0:
        prev = row.months.get(months[mi - 1])
        pp0 = (prev.plan_prev if prev else None) or Decimal(0)
        zu0 = (prev.zaya_utv if prev else None) or Decimal(0)
        return r2(pp0 + pp - zu0 - zu + km)
    return r2(pp - zu + km)


def compute_rollup(operands: ScreenOperands) -> ScreenRollup:
    """Полная сборка витрины от операндов — вход golden-теста паритета (REQ-8).

    Порядок сумм и квантований — порт `computeAll` (`formulas.ts`): группы — по
    `operands.groups`, строки группы — по порядку `rows`.
    """
    months = operands.months
    locks = operands.locks or (False,) * len(months)
    if len(locks) != len(months):
        raise ValueError(f"locks ({len(locks)}) обязан равняться месяцам ({len(months)})")
    fo = first_open_idx(locks)

    row_calc: dict[tuple[str, str], list[RowMonthCalc]] = {}
    for row in operands.rows:
        per: list[RowMonthCalc] = []
        for mi, month in enumerate(months):
            cur = row.months.get(month)
            km = correction_value(operands.corrections, row.direction, row.group, month)
            zu = cur.zaya_utv if cur else None
            ez = _ez_at(row, months, mi, locks, fo, km if km is not None else Decimal(0))
            pn = r2((zu or Decimal(0)) + ez)
            has_operands = bool(
                (cur is not None and cur.has_any) or km is not None
            )
            per.append(RowMonthCalc(ez=ez, pn=pn, has_operands=has_operands))
        row_calc[(row.direction, row.group)] = per

    group_calc: dict[str, list[GroupMonthCalc]] = {}
    for g in operands.groups:
        rows_of_group = [r for r in operands.rows if r.group == g.group]
        # В9: остатки группы — единая сумма за весь слепок (None — ни у одной строки нет).
        ost_total_raw = Decimal(0)
        ost_any = False
        for row in rows_of_group:
            for month in months:
                value = row.months.get(month)
                ost = value.ost if value else None
                if ost is not None:
                    ost_total_raw += ost
                    ost_any = True
        ost_total = r2(ost_total_raw) if ost_any else None
        per_group: list[GroupMonthCalc] = []
        for mi, month in enumerate(months):
            ez_sum = Decimal(0)
            pn_sum = Decimal(0)
            for row in rows_of_group:
                calc = row_calc.get((row.direction, row.group))
                if calc is not None:
                    ez_sum += calc[mi].ez
                    pn_sum += calc[mi].pn
            gm = g.months.get(month)
            zap = gm.zap if gm else None
            brak = gm.brak if gm else None
            zmb = r2((zap or Decimal(0)) - (brak or Decimal(0)))
            tr = transfer_cell(g.group, month, operands.transfers)
            ost_in = ost_total if (ost_total is not None and month == operands.ost_assign) else ZERO
            pv = r2(zmb + ost_in + r2(ez_sum) + tr)
            has_operands = bool(
                (gm is not None and gm.has_any)
                or ost_in != ZERO
                or ez_sum != ZERO
                or tr != ZERO
            )
            per_group.append(
                GroupMonthCalc(
                    ez=r2(ez_sum),
                    pn=r2(pn_sum),
                    tr=tr,
                    ost_in=ost_in,
                    ost_total=ost_total,
                    pv=pv,
                    has_operands=has_operands,
                )
            )
        group_calc[g.group] = per_group

    gold = operands.gold or frozenset(g.group for g in operands.groups)
    balances: list[BalanceMonth] = []
    for mi, month in enumerate(months):
        b1 = Decimal(0)
        b2 = Decimal(0)
        for g in operands.groups:
            if g.group not in gold:
                continue
            calc = group_calc.get(g.group)
            if calc is not None:
                b1 += calc[mi].pn
                b2 += calc[mi].pv
        balances.append(
            BalanceMonth(
                month=month, b1=r2(b1), b2=r2(b2), d1=None, d2=None, div=None
            )
        )
    for i in range(1, len(balances)):
        prev = balances[i - 1]
        cur = balances[i]
        d1 = r2(cur.b1 - prev.b1)
        d2 = r2(cur.b2 - prev.b2)
        balances[i] = BalanceMonth(
            month=cur.month, b1=cur.b1, b2=cur.b2, d1=d1, d2=d2, div=r2(d1 - d2)
        )

    return ScreenRollup(row_calc=row_calc, group_calc=group_calc, balances=balances)

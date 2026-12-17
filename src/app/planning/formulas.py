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

from collections.abc import Collection, Mapping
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
class DirGroupMonthOperands:
    """Запуск/брак пары (направление × группа) за месяц — разрез REQ-1 (033).

    Групповой разрез (`GroupOperands`) — плоская сумма направлений, а «Расчётный
    выпуск» нужен ПО НАПРАВЛЕНИЮ: операнды несут пары. Значения — те же факты
    слепка (3 знака), дублирования нет — «направление × группа × месяц × вид».
    """

    zap: Decimal | None
    brak: Decimal | None


@dataclass(frozen=True, slots=True)
class DirGroupOperands:
    direction: str
    group: str
    months: dict[date, DirGroupMonthOperands]


@dataclass(frozen=True, slots=True)
class ManualCorrection:
    """Действующая корректировка: абсолют, граммы (оси равны)."""

    direction: str
    group: str
    month: date
    value: Decimal


@dataclass(frozen=True, slots=True)
class ManualTransfer:
    """Действующий перенос: знаковая масса (в from −M, в to +M; минус = обратный
    перенос X+1 → X — 033/П.6, конвенция §5)."""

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
    #: 033/REQ-1: направленческий разрез запуска/брака — «Расчётный выпуск» по
    #: направлениям (запущено/брак сворачиваются и по парам, не только по группам).
    dir_groups: tuple[DirGroupOperands, ...] = ()
    #: 033/REQ-4: месяц среза слепка (первый день месяца as_of). Закрытость
    #: месяца — от НЕГО (месяц < as_of — закрыт; равен — месяц as_of; больше —
    #: будущий), НЕ от замков экрана: замки — ручной срез ввода, брак — факт.
    #: None — слепка нет (фикстуры): рабочее значение брака = факт.
    as_of_month: date | None = None
    #: 033/REQ-3: справочник «% планового брака» (код группы → доля). Отсутствие
    #: записи — 0% (NULL-политика: прогноз 0, рабочее = max(факт, 0) = факт).
    scrap_rates: Mapping[str, Decimal] = field(default_factory=dict)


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
    #: 033/REQ-4: брак — РАБОЧЕЕ значение: закрытый месяц = факт; месяц as_of =
    #: max(факт, фактЗапуск × %АГ); будущий = 0. В формуле ПВ — только оно.
    brak: Decimal = ZERO
    #: Факт брака (сырьё тултипа «факт X · прогноз Y»); None — факта нет.
    brak_fact: Decimal | None = None
    #: Прогнозная часть (фактЗапуск × %АГ) — только в месяце as_of; None — прочие.
    brak_forecast: Decimal | None = None


@dataclass(frozen=True, slots=True)
class DirMonthCalc:
    """Расчёт месяца НАПРАВЛЕНИЯ (033/REQ-1): операнды «Расчётного выпуска».

    Сумма пар (направление × группа) и строк заказов направления: запущено и
    брак — рабочее значение REQ-4 (брак пары квантуется, сумма по группам —
    НЕ равна групповому рабочему: max не аддитивен, направленческая сумма
    считается по парам независимо — осознанное решение REQ-1).
    """

    #: Σ факта запуска пар направления; None — запуска нет ни у одной пары.
    zap: Decimal | None
    #: Σ рабочих значений брака пар (REQ-4).
    brak: Decimal
    #: Σ факта брака пар; None — факта нет.
    brak_fact: Decimal | None
    #: Σ прогнозов пар — только в месяце as_of (REQ-4); None — прочие месяцы.
    brak_forecast: Decimal | None
    #: Σ остатков строк направления за месяц; None — ни у одной строки нет.
    ost: Decimal | None
    #: ЕщеЗаяв направления = Σ ЕщеЗаяв строк.
    ez: Decimal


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
    #: 033/REQ-1: расчёт по направлениям («Расчётный выпуск»: zap/брак/ост/ЕщеЗаяв).
    dir_calc: dict[str, list[DirMonthCalc]]


def first_open_idx(locks: tuple[bool, ...]) -> int:
    """Индекс первого открытого месяца (M1); −1 — открытых нет."""
    for i, is_open in enumerate(locks):
        if is_open:
            return i
    return -1


def working_brak(
    month: date,
    zap: Decimal | None,
    brak: Decimal | None,
    rate: Decimal,
    as_of_month: date | None,
) -> tuple[Decimal, Decimal | None]:
    """Брак(X) — РАБОЧЕЕ значение (033/REQ-4, решение владельца 14.12).

    Возвращает ``(рабочее, прогноз)``: рабочее входит во все формулы (ПВ,
    балансы, свёртка записи); прогноз — только в месяце as_of (тултип
    «факт X · прогноз Y»), в прочих месяцах None.

      X закрыт (``month < as_of``) → факт (None = 0);
      X = месяц as_of → ``max(факт, фактЗапуск × %АГ)``;
      X будущий → 0.

    Закрытость — от месяца as_of СЛЕПКА, не от замков экрана (замки — ручной
    срез ввода, брак — факт). ``as_of_month=None`` (слепка нет — фикстуры):
    всё «закрыто» → факт, конcервативно — факт брака не теряется.
    """
    if as_of_month is None or month < as_of_month:
        return r2(brak or Decimal(0)), None
    if month == as_of_month:
        forecast = r2((zap or Decimal(0)) * rate)
        return max(r2(brak or Decimal(0)), forecast), forecast
    return ZERO, None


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
            # 033/REQ-4: брак — рабочее значение (закрытый = факт; as_of =
            # max(факт, фактЗапуск × %АГ); будущий = 0); ПВ — по рабочему.
            brak_work, brak_forecast = working_brak(
                month, zap, brak, operands.scrap_rates.get(g.group, Decimal(0)),
                operands.as_of_month,
            )
            zmb = r2((zap or Decimal(0)) - brak_work)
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
                    brak=brak_work,
                    brak_fact=brak,
                    brak_forecast=brak_forecast,
                )
            )
        group_calc[g.group] = per_group

    # 033/REQ-1: направленческий расчёт — операнды «Расчётного выпуска»:
    # (ΣЗапуск − ΣБрак рабочего) + Остатки + ΣЕщеЗаяв по направлениям. Состав
    # направлений — пары dir_groups ∪ строки заказов (ost/ez живут в строках);
    # сортировка — детерминизм golden-эталона (как rows/groups).
    dir_codes: set[str] = {dg.direction for dg in operands.dir_groups}
    dir_codes.update(row.direction for row in operands.rows)
    dir_calc: dict[str, list[DirMonthCalc]] = {}
    for direction in sorted(dir_codes):
        pairs_of_dir = [dg for dg in operands.dir_groups if dg.direction == direction]
        rows_of_dir = [r for r in operands.rows if r.direction == direction]
        per_dir: list[DirMonthCalc] = []
        for mi, month in enumerate(months):
            zap_any = False
            zap_sum = Decimal(0)
            brak_sum = Decimal(0)
            fact_any = False
            fact_sum = Decimal(0)
            forecast_any = False
            forecast_sum = Decimal(0)
            for dg in pairs_of_dir:
                gm = dg.months.get(month)
                if gm is None:
                    continue
                if gm.zap is not None:
                    zap_sum += gm.zap
                    zap_any = True
                if gm.brak is not None:
                    fact_sum += gm.brak
                    fact_any = True
                brak_work, forecast = working_brak(
                    month, gm.zap, gm.brak,
                    operands.scrap_rates.get(dg.group, Decimal(0)),
                    operands.as_of_month,
                )
                brak_sum += brak_work
                if forecast is not None:
                    forecast_sum += forecast
                    forecast_any = True
            ez_sum = Decimal(0)
            ost_sum = Decimal(0)
            ost_any = False
            for row in rows_of_dir:
                calc = row_calc.get((row.direction, row.group))
                if calc is not None:
                    ez_sum += calc[mi].ez
                om = row.months.get(month)
                if om is not None and om.ost is not None:
                    ost_sum += om.ost
                    ost_any = True
            per_dir.append(
                DirMonthCalc(
                    zap=r2(zap_sum) if zap_any else None,
                    brak=r2(brak_sum),
                    brak_fact=r2(fact_sum) if fact_any else None,
                    brak_forecast=r2(forecast_sum) if forecast_any else None,
                    ost=r2(ost_sum) if ost_any else None,
                    ez=r2(ez_sum),
                )
            )
        dir_calc[direction] = per_dir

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

    return ScreenRollup(
        row_calc=row_calc,
        group_calc=group_calc,
        balances=balances,
        dir_calc=dir_calc,
    )


# ─── Итоги направления за пересечение (033/REQ-1, REQ-2) ───────────────────────────


def release_output(
    per: list[DirMonthCalc] | None,
    months: tuple[date, ...],
    basis_months: Collection[date],
) -> Decimal | None:
    """«Расчётный выпуск» направления за ПЕРЕСЕЧЕНИЕ (033/REQ-1) — точный порт
    TS `releaseOutput` (`formulas.ts`; паритет — общая фикстура 033).

    (ΣЗапуск − ΣБрак_рабочий) + Остатки + ΣЕщеЗаяв по месяцам окна, где у
    базиса есть плановые строки, БЕЗ переносов — одной суммой. Пересечения
    нет (базиса нет/пуст) — None («—» на экране, как «Изм от»); направления
    в разрезе нет (ни пар, ни строк) — 0: «—» только про отсутствие
    пересечения.
    """
    if not basis_months:
        return None
    if per is None:
        return ZERO
    total = Decimal(0)
    for mi, month in enumerate(months):
        if month not in basis_months:
            continue
        calc = per[mi]
        total += (calc.zap or Decimal(0)) - calc.brak + (calc.ost or Decimal(0)) + calc.ez
    return r2(total)


def release_orders(
    row_calc: Mapping[tuple[str, str], list[RowMonthCalc]],
    direction: str,
    months: tuple[date, ...],
    basis_months: Collection[date],
) -> Decimal:
    """Σ ПланНовый строк направления за ПЕРЕСЕЧЕНИЕ (033/REQ-2, Δзаказов).

    Порт TS `releaseOrders` (паритет — общая фикстура 033). Пустое
    пересечение caller не допускает (блок воспроизведения не собирается),
    сумма по пустому фильтру — 0.
    """
    total = Decimal(0)
    for (row_direction, _group), per in row_calc.items():
        if row_direction != direction:
            continue
        for mi, month in enumerate(months):
            if month in basis_months:
                total += per[mi].pn
    return r2(total)

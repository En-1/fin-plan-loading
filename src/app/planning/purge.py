"""Удаление версии планового регистра — единственный путь, которым его строки исчезают (F10).

Модуль знает про SQLAlchemy, но НЕ про FastAPI: доменные отказы поднимаются исключениями, коды
HTTP расставляет роутер.

Что здесь есть и чего нет:

  - **последствие удаления** считается ДО удаления и одинаково для сухого и реального прогона —
    расхождение «предпросмотр показал одно, удалило другое» невозможно по построению, потому что
    это один и тот же код с одним и тем же входом;
  - **политики ретенции нет.** Гранула — версия, адресованная идентификатором; никаких масок по
    имени файла, диапазонов дат и «удалить всё тестовое». Поэтому здесь ОДИН модуль, а не пара
    «отбор по правилу + исполнение», как у захвата (`app.capture.retention` + `app.capture.purge`):
    второй уровень был бы разделением без предмета.

Гарантии, которые держит модуль:

  - **сухой прогон не меняет ни строк, ни признаков.** Запись в журнал он создаёт — с `mode = dry`,
    чтобы факт «смотрели предпросмотр и не стали» тоже был доказуем;
  - **аудит существует ДО разрушения.** Отметка `rows_purged_at` и запись журнала пишутся в ОДНОЙ
    транзакции до удаления первой порции: смерть процесса на середине не должна оставить
    разрушенную версию без свидетельства о том, что в ней было;
  - **метаданные версии не удаляются никогда** — ни при удалении строк, ни при нулевом их числе.
    Запись `load_batch` остаётся со всеми полями, включая `row_count` (объявленное при загрузке
    число, а не счётчик текущих строк) и `capture_id` (единственное, что закрепляет версию захвата
    от ретенции: потеряв его, мы бы освободили чужую версию под удаление как побочный эффект);
  - **число удалённых строк — фактическое.** При прерывании журнал показывает, сколько успели.

**Главное отличие от `app.capture.purge`, на котором легко ошибиться при копировании.**
У захвата ключ порции — `capture_row.row_no`, нумерация ВНУТРИ версии. Здесь ключ порции —
`plan_output_fact.id`, идентификатор ГЛОБАЛЬНЫЙ для всей таблицы. Поэтому условие
`load_batch_id = :victim` в `DELETE` не «уточнение для читателя», а единственное, что отделяет
строки удаляемой версии от строк всех остальных: без него диапазон `id <= :upper` снёс бы чужие
версии целиком. Закрыто тестом на перемешанных идентификаторах
(`tests/test_plan_purge_chunks.py`).

**Отступления от принципа III, зафиксированные в plan.md → Complexity Tracking:**

1. Удаление идёт порциями с фиксацией каждой, а не одной транзакцией (порог эскалации блокировок
   MS SQL ~5000 на объект, раздувание журнала ОБЩЕЙ платформенной БД).
2. Удаление адресное, а не по опубликованному правилу ретенции: правило, отбирающее «тестовые»
   версии, потребовало бы эвристики, а необратимая операция по эвристике недопустима.
3. **Промежуточное состояние наблюдаемо потребителем** — и скрыть его невозможно: потребители
   читают регистр прямым SQL (принцип II), состояний сервиса они не видят. Приём F8.2 (состояние
   `purging` + пустое чтение) работал потому, что путь чтения захвата — эндпоинт сервиса.
   Смягчение — в форме состояния: кортежи переходят к предыдущей версии независимо друг от друга,
   поэтому любое промежуточное состояние есть ПРЕФИКС конечного, а не третий, несогласованный
   вариант. Для пути чтения самого сервиса окно закрыто для `/batches/rows` и `/batches/export`
   (`app.planning.queries` не отдаёт строк версии с выставленной отметкой) и для сверки САМОЙ
   очищаемой версии (`409`, FR-026). `current_plan_statement()` признак не фильтрует: сверка
   ДРУГОЙ версии того же показателя в этом окне увидит частично удалённый набор — там действует
   та же гарантия префикса, что и у потребителя, а не полное закрытие.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, replace
from datetime import date, datetime

from sqlalchemy import Select, case, delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.planning.queries import DIMENSION_COLUMNS, current_plan_statement
from db.models import LoadBatch, PlanBatchPurge, PlanOutputFact, db_now

log = logging.getLogger("fin_plan.planning.purge")

#: Режимы прогона. Значения попадают в журнал и в ответ, поэтому это константы, а не литералы.
MODE_DRY = "dry"
MODE_REAL = "real"


class PlanBatchNotFoundError(Exception):
    """Версии с таким идентификатором в журнале загрузок нет."""


class PlanBatchAlreadyPurgedError(Exception):
    """Строки версии уже удалены: отметка выставлена И строк в регистре ноль.

    Отдельно от «прерванного прогона» (отметка есть, строки остались) — тот НЕ отказ, а повод
    дочистить. См. `plan_version_purge`.
    """


class PlanPurgeAlreadyRunningError(Exception):
    """Отметка очистки уже выставлена: прогон идёт либо был прерван (F10, S5 ревью).

    Закрывает ДВА способа получить неоднозначный журнал, и оба — про одновременность:

      - **гонка на старте.** Два подтверждённых вызова по версии с пустой отметкой оба проходили бы
        подготовку, оба открывали запись в журнале и ДЕЛИЛИ между собой строки: две записи, сумма
        `rows_deleted` которых равна `rows_total`, и ни одна не отражает факта целиком. Лишних строк
        не удаляется — но журнал перестаёт быть однозначным свидетельством, а именно эту роль ему
        отвёл принцип III. Закрыто условной простановкой отметки (`_begin_purge`);
      - **вызов во время ИДУЩЕГО прогона.** Отметка уже стоит, строки ещё есть — снаружи это
        неотличимо от прерванного прогона, и трактовать такой вызов как дочистку значило бы
        оставить окно длиной во весь прогон, а не в миллисекунды (найдено вторым проходом ревью).
        Поэтому дочистка требует ЯВНОГО `resume=true`: человек утверждает, что прогон именно
        прерван, а не идёт. Без флага — этот отказ.

    То есть `resume` — тот же приём, что `confirm`: утвердительная форма там, где ошибка молчалива.
    Дочистка от неё выигрывает дважды — она перестаёт быть исходом по умолчанию для состояния,
    которое сервис различить не может.
    """


@dataclass(frozen=True)
class DeletionImpact:
    """Последствие удаления версии для того, что видит потребитель.

    Четыре числа считаются запросом, пятое (`rows_shadowed`) выводится. Оно отдаётся ЯВНО, а не
    оставляется на вычитание получателю: именно по нему оператор отличает «убираю мусор» от
    «меняю действующий план», и арифметика в момент такого решения — лишний шанс ошибиться.
    """

    #: Сколько строк версии подлежит удалению.
    rows_total: int
    #: Сколько из них выигрывают правило «текущий план» — их удаление НАБЛЮДАЕМО потребителем.
    rows_in_current_plan: int
    #: Сколько кортежей из предыдущего числа вернётся к более СТАРОЙ версии (значение изменится).
    tuples_reverting: int

    @property
    def tuples_disappearing(self) -> int:
        """Сколько кортежей исчезнет из плана совсем: ни в одной другой версии их нет.

        Выводится, а не считается вторым запросом: внутри одной версии кортеж измерений уникален
        (`uq_plan_output_fact_version`), поэтому строка и кортеж соответствуют один к одному, и
        `reverting + disappearing = rows_in_current_plan` — не совпадение, а инвариант.
        """
        return self.rows_in_current_plan - self.tuples_reverting

    @property
    def rows_shadowed(self) -> int:
        """Сколько строк удаляется НЕЗАМЕТНО: их уже перекрыла более новая версия."""
        return self.rows_total - self.rows_in_current_plan


@dataclass(frozen=True)
class BatchFacts:
    """Метаданные версии ЗНАЧЕНИЯМИ, а не ORM-объектом.

    Почему не `LoadBatch`: прогон удаления состоит из НЕСКОЛЬКИХ транзакций, а после `commit()`
    атрибуты ORM-объекта истекают, и первое же обращение к ним пытается сходить в БД — в async
    это `MissingGreenlet`, то есть 500 на успешно выполненной операции. Снимок значений, взятый
    ДО прогона, свободен от этого по построению и заодно точно отвечает на вопрос «что было в
    версии на момент решения».
    """

    load_batch_id: int
    loaded_at: datetime
    loaded_by: str
    source_file: str
    param_year: int
    param_plan_kind: str
    as_of: date | None
    #: Объявленное при загрузке число строк — НЕ счётчик текущих. При очистке не меняется.
    row_count: int
    #: `None` = строки на месте; заполнено = удалены ИЛИ удаляются.
    rows_purged_at: datetime | None


@dataclass(frozen=True)
class PurgeTarget:
    """Версия, готовая к прогону: снимок метаданных, посчитанное последствие, признак дочистки."""

    batch: BatchFacts
    impact: DeletionImpact
    chunk_rows: int
    #: Истина — отметка очистки уже стояла, а строки остались: прерванный прогон, идёт дочистка.
    resumed: bool


@dataclass(frozen=True)
class PurgeOutcome:
    """Результат прогона — то, что уходит в ответ и уже записано в журнал."""

    purge_id: int
    mode: str
    requested_by: str
    started_at: datetime
    finished_at: datetime | None
    chunk_rows: int
    resumed: bool
    impact: DeletionImpact
    rows_deleted: int
    #: Снимок метаданных версии; `rows_purged_at` — ПОСЛЕ прогона (у реального он заполнен).
    batch: BatchFacts

    @property
    def load_batch_id(self) -> int:
        return self.batch.load_batch_id


def _in_plan_and_reverting_statement(load_batch_id: int) -> Select:
    """Запрос `(COUNT(*), SUM(флаг))`, дающий `rows_in_current_plan` и `tuples_reverting`.

    Вынесен из `measure_impact` в модульный уровень РАДИ ТЕСТИРУЕМОСТИ ФОРМЫ SQL: тест
    (`tests/test_plan_purge_impact.py::test_no_aggregate_sits_directly_over_a_subquery_on_mssql`)
    компилирует именно этот объект под `mssql.dialect()` и проверяет, что ни один агрегат не
    стоит прямо над подзапросом — иначе на бою этот же запрос падает `msg 130` (авария F10,
    2026-08-25). Пересборка эквивалентного запроса в тесте с нуля этого бы не поймала: расхождение
    теста и кода — ровно то, что уже один раз случилось (SQLite принимал форму, которая ломала бой).

    **Производная таблица, а не агрегат над `CASE WHEN EXISTS`.** `SUM(CASE WHEN EXISTS (…) THEN 1
    ELSE 0 END)` компилируется и выполняется на SQLite, но на MS SQL даёт `Cannot perform an
    aggregate function on an expression containing an aggregate or a subquery` — агрегат не может
    стоять над выражением с подзапросом. Лечится опусканием `CASE WHEN EXISTS` на уровень ниже:
    сначала производная таблица с флагом на каждую строку версии в текущем плане, затем `COUNT`/
    `SUM` над обычной колонкой этой таблицы — форма портируется на оба диалекта.

    Как считается флаг «вернётся к предыдущей версии»: коррелированный `EXISTS` — есть ли строка с
    ТЕМ ЖЕ кортежем измерений в какой-нибудь ДРУГОЙ версии. Если есть, после удаления одна из них
    выиграет правило и значение в плане изменится; если нет — кортеж исчезнет совсем. `EXISTS`,
    а не `JOIN`: нужен факт наличия, а `JOIN` размножил бы строку кортежа по числу перекрывающих
    версий. Сравнение на равенство корректно без `IS NULL`-ветвей: все шесть измерений `NOT NULL`.

    Состав измерений — `queries.DIMENSION_COLUMNS`, тот же кортеж, по которому правило чтения
    делает `PARTITION BY`. Перечислять шесть колонок заново нельзя: F9.1 показала, чем кончается
    забытое измерение — строка молча исчезает из ответа, и дефект не падает.

    `rows_in_current_plan` и `tuples_reverting` — ОДНИМ запросом, а не двумя: оба числа обязаны
    быть из одного снимка «текущего плана» (READ COMMITTED по умолчанию не даёт этой гарантии при
    двух отдельных запросах, а инвариант FR-006 `reverting + disappearing = in_current_plan`
    иначе мог бы не сойтись под конкурентной записью).

    `rows_total` (третье число `DeletionImpact`) при этом СВОЙ, отдельный запрос
    (`measure_impact`, простой `COUNT` по `plan_output_fact`) — и это осознанно, не то же самое
    упущение, от которого защищает объединение выше: `rows_total` не участвует в инварианте
    FR-006, а его рассинхрон с этим снимком под конкурентной загрузкой — уже названный в spec.md
    (Edge Cases, «Одновременная загрузка новой версии во время удаления») риск, который решает не
    SQL, а порядок операций самого прогона.
    """
    current = current_plan_statement().subquery()
    other = aliased(PlanOutputFact)
    same_tuple_elsewhere = (
        select(other.id)
        .where(
            *[
                getattr(other, column.key) == current.c[column.key]
                for column in DIMENSION_COLUMNS
            ],
            other.load_batch_id != load_batch_id,
        )
        .exists()
    )
    flagged = (
        select(case((same_tuple_elsewhere, 1), else_=0).label("reverts"))
        .select_from(current)
        .where(current.c.load_batch_id == load_batch_id)
        .subquery()
    )
    return select(
        func.count(),
        # COALESCE: у пустой выборки SUM даёт NULL, и «версии в плане нет» превратилось бы в
        # `None` вместо нуля.
        func.coalesce(func.sum(flagged.c.reverts), 0),
    ).select_from(flagged)


async def measure_impact(session: AsyncSession, load_batch_id: int) -> DeletionImpact:
    """Посчитать последствие удаления версии, НЕ меняя ничего.

    Правило «текущий план» берётся функцией `queries.current_plan_statement()` — той самой,
    которую публикует контракт регистра и повторяют потребители в своём SQL. Второй реализации
    этого правила в сервисе нет и быть не должно: посчитай мы «актуальность» своей формулой, она
    могла бы разойтись с тем, что читает потребитель, — и разошлась бы МОЛЧА, потому что оба
    запроса выполняются без ошибки.

    Форма агрегатного запроса (`rows_in_current_plan`, `tuples_reverting`) и её MS SQL-грабля —
    в докстринге `_in_plan_and_reverting_statement`.
    """
    rows_total = await session.scalar(
        select(func.count())
        .select_from(PlanOutputFact)
        .where(PlanOutputFact.load_batch_id == load_batch_id)
    )

    in_plan, reverting = (
        await session.execute(_in_plan_and_reverting_statement(load_batch_id))
    ).one()

    return DeletionImpact(
        rows_total=rows_total or 0,
        rows_in_current_plan=in_plan or 0,
        tuples_reverting=reverting or 0,
    )


async def plan_version_purge(
    session: AsyncSession, load_batch_id: int, *, chunk_rows: int, resume: bool = False
) -> PurgeTarget:
    """Подготовить прогон: прочитать версию, посчитать последствие, определить состояние.

    Ничего не меняет — этой функцией пользуются оба режима.

    Raises:
        PlanBatchNotFoundError: версии нет. Прогон не открывается и в журнал не пишется:
            журнал фиксирует прогоны, а этого не было.
        PlanBatchAlreadyPurgedError: строки уже удалены. Отказ в ЛЮБОМ режиме, включая сухой:
            предпросмотр без предмета — не безопасное поведение, а бесполезная запись в журнале.
        ValueError: размер порции меньше единицы.

    Raises (продолжение):
        PlanPurgeAlreadyRunningError: отметка стоит, строки остались, а `resume` не передан.

    **Критерий «уже удалены» — отметка стоит И строк ноль**, а не просто «отметка стоит». Разница
    существенна: отметка ставится ДО первой порции, поэтому прерванный прогон оставляет версию с
    отметкой и частью строк. По более простому критерию такая версия навсегда осталась бы в худшем
    из состояний — половина строк, скрытых от чтения сервисом и видимых потребителю прямым SQL, —
    и дочистить её через сервис было бы нельзя, а принцип II запрещает чистить руками в БД.
    Дополнительной цены у точного критерия нет: число строк всё равно считается для `rows_total`.
    """
    if chunk_rows < 1:
        # Защита от «порции нулевого размера»: цикл удаления не завершился бы. Роутер до этого
        # не доводит (`Query(ge=1)`), но модуль вызывается и напрямую — из тестов и, возможно,
        # из будущего кода.
        raise ValueError("Размер порции удаления должен быть не меньше 1")

    batch = await _read_batch_facts(session, load_batch_id)
    if batch is None:
        raise PlanBatchNotFoundError(f"Версия загрузки {load_batch_id} не найдена")

    impact = await measure_impact(session, load_batch_id)
    if batch.rows_purged_at is not None and impact.rows_total == 0:
        raise PlanBatchAlreadyPurgedError(
            f"Строки версии {load_batch_id} уже удалены "
            f"({batch.rows_purged_at.isoformat()}); повторное удаление невозможно"
        )

    if batch.rows_purged_at is not None and not resume:
        # Отметка стоит, строки остались. Снаружи это состояние неотличимо от «прогон идёт прямо
        # сейчас», а сервис различить их не может: незакрытый `finished_at` есть у обоих. Поэтому
        # дочистка требует ЯВНОГО подтверждения — иначе вызов во время идущего прогона молча стал
        # бы вторым прогоном, делящим строки с первым (найдено вторым проходом ревью).
        raise PlanPurgeAlreadyRunningError(
            f"У версии {load_batch_id} выставлена отметка очистки "
            f"({batch.rows_purged_at.isoformat()}), но строки остались ({impact.rows_total}): "
            "прогон идёт либо был прерван. Для дочистки прерванного прогона передайте resume=true"
        )

    return PurgeTarget(
        batch=batch,
        impact=impact,
        chunk_rows=chunk_rows,
        resumed=batch.rows_purged_at is not None,
    )


async def _read_batch_facts(session: AsyncSession, load_batch_id: int) -> BatchFacts | None:
    """Снимок метаданных версии значениями. `None` — версии нет.

    Выборкой колонок, а не `session.get()`: ORM-объект пережил бы `commit()` только с истёкшими
    атрибутами (см. докстринг `BatchFacts`). `capture_id`/`mapping_version` в снимок не входят —
    прогон их не трогает, и включать их значило бы делать вид, что снимок полон.
    """
    row = (
        await session.execute(
            select(
                LoadBatch.id,
                LoadBatch.loaded_at,
                LoadBatch.loaded_by,
                LoadBatch.source_file,
                LoadBatch.param_year,
                LoadBatch.param_plan_kind,
                LoadBatch.as_of,
                LoadBatch.row_count,
                LoadBatch.rows_purged_at,
            ).where(LoadBatch.id == load_batch_id)
        )
    ).one_or_none()
    if row is None:
        return None
    return BatchFacts(
        load_batch_id=row.id,
        loaded_at=row.loaded_at,
        loaded_by=row.loaded_by,
        source_file=row.source_file,
        param_year=row.param_year,
        param_plan_kind=row.param_plan_kind,
        as_of=row.as_of,
        row_count=row.row_count,
        rows_purged_at=row.rows_purged_at,
    )


async def delete_rows_in_chunks(
    session: AsyncSession, load_batch_id: int, *, chunk_rows: int, purge_id: int | None = None
) -> int:
    """Удалить строки версии ПОРЦИЯМИ по диапазону кластерного ключа. Вернуть сколько удалено.

    Каждая порция фиксируется отдельно (отступление № 1, см. докстринг модуля).

    **Почему диапазоном `id`, а не `TOP`/`LIMIT`/`IN`** — три отвергнутых способа, каждый по своей
    причине (см. «Грабли» `CLAUDE.md`):

      - `DELETE TOP (n)` — синтаксис только MS SQL, на SQLite тест не прошёл бы вовсе;
      - `DELETE … LIMIT n` — в SQLite доступно лишь при сборке с
        `SQLITE_ENABLE_UPDATE_DELETE_LIMIT`, которой в штатном `sqlite3` CPython нет;
      - `WHERE id IN (…5000 значений)` — при n = 5000 упирается в предел 2100 параметров MS SQL.

    Диапазон свободен от всех трёх: обычный `DELETE … WHERE`, три параметра на запрос независимо
    от размера порции, и при кластерном PK `id` это отрезок физического порядка.

    **Близнец этого цикла — `app.capture.purge.delete_rows_in_chunks`** (регистр захвата). Общий у
    них приём и его обоснование, а не код: ключи разной природы (см. абзац ниже), и обобщение
    потребовало бы собирать `DELETE` из имён таблицы и колонок — в пути УДАЛЕНИЯ это дороже, чем
    двадцать строк дублирования. Ссылка оставлена затем, чтобы правка одного цикла напомнила про
    второй.

    **Условие `load_batch_id = :victim` — не украшение.** В отличие от `capture_row.row_no`,
    нумерованного внутри версии, `id` глобален для всей таблицы: без этого условия диапазон
    `id <= upper` удалил бы строки ВСЕХ версий с меньшими идентификаторами.

    **Завершаемость** гарантирует граница, вычисленная ОДИН раз до цикла, а не наблюдение «строк
    больше нет»: последнее сделало бы число итераций зависящим от состояния данных. Обе границы
    берутся ИЗ ДАННЫХ, поэтому корректность не опирается ни на непрерывность `id`, ни на его
    начало. При дырах в диапазоне (версия писалась одновременно с другой загрузкой) порции
    окажутся меньше заявленной, а число запросов вырастет пропорционально размаху
    идентификаторов — но ни одна строка не останется и ни одна чужая не пострадает.

    `purge_id` — запись журнала, в которую после КАЖДОЙ порции дописывается фактически удалённое
    число строк, В ТОЙ ЖЕ транзакции, что и сама порция. Без этого «при прерывании журнал
    показывает, сколько успели» (FR-014) не выполнялось бы: `rows_deleted` заполнялся бы только
    финализацией, и смерть процесса между порциями оставляла бы `NULL`, то есть «неизвестно»
    вместо «успели N». Цена — один `UPDATE` на порцию (по 5000 строк каждая), то есть ничто по
    сравнению с самим удалением. Найдено гейтом `/speckit-verify`, В-2.
    """
    if chunk_rows < 1:
        # Своя защита, а не только в `plan_version_purge`: функция публичная и вызывается
        # напрямую (в том числе тестами), а цикл с нулевым шагом не завершается НИКОГДА.
        # Дублирование проверки здесь дешевле, чем бесконечный цикл в пути удаления.
        raise ValueError("Размер порции удаления должен быть не меньше 1")
    start, bound = (
        await session.execute(
            select(func.min(PlanOutputFact.id), func.max(PlanOutputFact.id)).where(
                PlanOutputFact.load_batch_id == load_batch_id
            )
        )
    ).one()
    if bound is None:
        return 0

    deleted = 0
    upper = start - 1
    while upper < bound:
        upper = min(upper + chunk_rows, bound)
        result = await session.execute(
            delete(PlanOutputFact).where(
                PlanOutputFact.load_batch_id == load_batch_id,
                PlanOutputFact.id <= upper,
            )
        )
        deleted += result.rowcount or 0
        if purge_id is not None:
            await session.execute(
                update(PlanBatchPurge)
                .where(PlanBatchPurge.purge_id == purge_id)
                .values(rows_deleted=deleted)
            )
        await session.commit()
    return deleted


async def _open_run(
    session: AsyncSession, target: PurgeTarget, *, mode: str, requested_by: str
) -> PlanBatchPurge:
    """Создать запись прогона. Числа последствия пишутся СРАЗУ и уже не меняются.

    Они — состояние регистра на момент решения, а не характеристика версии: пересчитать их потом
    невозможно (регистр другой, удалённой версии в нём нет). Характеристики САМОЙ версии здесь,
    наоборот, не дублируются — запись `load_batch` жива, и `JOIN` даёт их всегда. Это отличие от
    `CapturePurgeItem`, где копирование было вынужденным: там версия исчезала целиком.
    """
    # ВНИМАНИЕ на `rows_total` у ДОЧИСТКИ: там это число строк, ОСТАВШИХСЯ на момент дочистки, а
    # не исходный объём версии (его несёт запись первого, прерванного прогона). Складывать
    # `rows_total` двух записей об одной версии нельзя — выйдет больше, чем в версии было.
    # Замечание гейта `/speckit-review`.
    run = PlanBatchPurge(
        load_batch_id=target.batch.load_batch_id,
        mode=mode,
        requested_by=requested_by,
        chunk_rows=target.chunk_rows,
        rows_total=target.impact.rows_total,
        rows_in_current_plan=target.impact.rows_in_current_plan,
        tuples_reverting=target.impact.tuples_reverting,
        tuples_disappearing=target.impact.tuples_disappearing,
        resumed=target.resumed,
    )
    session.add(run)
    await session.flush()
    await session.refresh(run)
    return run


async def _finish_run(session: AsyncSession, purge_id: int, rows_deleted: int) -> datetime:
    """Закрыть прогон фактическим числом строк. Незакрытый `finished_at` — признак прерывания."""
    await session.execute(
        update(PlanBatchPurge)
        .where(PlanBatchPurge.purge_id == purge_id)
        .values(finished_at=db_now(), rows_deleted=rows_deleted)
    )
    await session.commit()
    return await session.scalar(
        select(PlanBatchPurge.finished_at).where(PlanBatchPurge.purge_id == purge_id)
    )


async def execute_purge(
    session: AsyncSession, target: PurgeTarget, *, confirm: bool, requested_by: str
) -> PurgeOutcome:
    """Исполнить прогон. Без `confirm` — сухой: ничего не удаляется.

    Дефолт направлен в безопасную сторону не здесь, а на входе (`confirm` по умолчанию ложь):
    забытый параметр обязан давать предпросмотр, а не удаление.

    Порядок транзакций реального прогона:

      1. отметка `rows_purged_at` + запись журнала — ОДНОЙ транзакцией, ДО первой порции. Если
         процесс умрёт на первой же порции, в журнале уже сказано, какая версия разрушается и
         что в ней было. Обратный порядок оставил бы разрушенную версию без свидетельства — то
         есть нарушил бы принцип III в самом чувствительном месте;
      2. порции удаления, каждая своей транзакцией;
      3. финализация: `finished_at` и ФАКТИЧЕСКОЕ число удалённых строк.

    У сухого прогона шага 2 нет, поэтому запись создаётся и закрывается одной транзакцией:
    прерывать нечего, а незакрытый `finished_at` должен означать ровно «прогон прерван».
    """
    mode = MODE_REAL if confirm else MODE_DRY

    if mode == MODE_DRY:
        run = await _open_run(session, target, mode=mode, requested_by=requested_by)
        finished_at = await _finish_run(session, run.purge_id, 0)
        outcome = _outcome(target, run, mode=mode, finished_at=finished_at, rows_deleted=0)
        log.info(
            "Сухой прогон удаления версии плана %s: строк=%s, в текущем плане=%s, "
            "вернётся=%s, исчезнет=%s, незаметно=%s",
            target.batch.load_batch_id,
            target.impact.rows_total,
            target.impact.rows_in_current_plan,
            target.impact.tuples_reverting,
            target.impact.tuples_disappearing,
            target.impact.rows_shadowed,
        )
        return outcome

    run = await _begin_purge(session, target, requested_by=requested_by)
    rows_deleted = await delete_rows_in_chunks(
        session,
        target.batch.load_batch_id,
        chunk_rows=target.chunk_rows,
        purge_id=run.purge_id,
    )
    finished_at = await _finish_run(session, run.purge_id, rows_deleted)
    # Отметка перечитывается из БД, а не подставляется временем приложения: в ответе должен стоять
    # момент СУБД — тот же, который увидит потребитель, читающий журнал загрузок.
    purged_at = await session.scalar(
        select(LoadBatch.rows_purged_at).where(LoadBatch.id == target.batch.load_batch_id)
    )
    outcome = _outcome(
        target,
        run,
        mode=mode,
        finished_at=finished_at,
        rows_deleted=rows_deleted,
        rows_purged_at=purged_at,
    )
    log.info(
        "Удалена версия плана %s: строк удалено=%s (планировалось %s), было в текущем плане=%s, "
        "вернулось к предыдущей версии=%s, исчезло=%s, дочистка=%s, автор=%s",
        target.batch.load_batch_id,
        rows_deleted,
        target.impact.rows_total,
        target.impact.rows_in_current_plan,
        target.impact.tuples_reverting,
        target.impact.tuples_disappearing,
        target.resumed,
        requested_by,
    )
    return outcome


async def _begin_purge(
    session: AsyncSession, target: PurgeTarget, *, requested_by: str
) -> PlanBatchPurge:
    """Транзакция 1 реального прогона: отметка очистки И запись журнала.

    Отметка выставляется ТОЛЬКО если её ещё нет: у дочистки прерванного прогона она уже стоит, и
    перезапись затёрла бы момент, когда строки НАЧАЛИ исчезать, — а именно он отвечает на вопрос
    «с какого времени потребитель видел неполную версию».
    """
    if target.batch.rows_purged_at is None:
        # УСЛОВНЫЙ `UPDATE`: `rows_purged_at IS NULL` в `WHERE` превращает простановку отметки в
        # захват права на прогон. Два одновременных вызова оба доходят сюда с пустой отметкой, но
        # выставит её ровно один — второй увидит `rowcount = 0` и получит отказ вместо того, чтобы
        # поделить строки с первым и оставить в журнале два половинчатых свидетельства. Стоит это
        # ноль дополнительных запросов: `WHERE` мы всё равно писали.
        claimed = await session.execute(
            update(LoadBatch)
            .where(
                LoadBatch.id == target.batch.load_batch_id,
                LoadBatch.rows_purged_at.is_(None),
            )
            .values(rows_purged_at=db_now())
        )
        if not claimed.rowcount:
            await session.rollback()
            raise PlanPurgeAlreadyRunningError(
                f"Прогон удаления версии {target.batch.load_batch_id} уже начат: "
                "дождитесь его завершения"
            )
    run = await _open_run(session, target, mode=MODE_REAL, requested_by=requested_by)
    await session.commit()
    return run


def _outcome(
    target: PurgeTarget,
    run: PlanBatchPurge,
    *,
    mode: str,
    finished_at: datetime | None,
    rows_deleted: int,
    rows_purged_at: datetime | None = None,
) -> PurgeOutcome:
    """Собрать отчёт. `rows_purged_at` подменяет значение снимка: у реального прогона оно новое."""
    batch = target.batch
    if rows_purged_at is not None:
        batch = replace(batch, rows_purged_at=rows_purged_at)
    return PurgeOutcome(
        purge_id=run.purge_id,
        mode=mode,
        requested_by=run.requested_by,
        started_at=run.started_at,
        finished_at=finished_at,
        chunk_rows=target.chunk_rows,
        resumed=target.resumed,
        impact=target.impact,
        rows_deleted=rows_deleted,
        batch=batch,
    )

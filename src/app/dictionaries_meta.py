"""Мета-реестр справочников.

Один источник правды для API и UI: какие справочники есть, какие у них поля,
как поля называются по-русски и как их валидировать. Фронтенд не хардкодит
формы — он строит их по ответу GET /api/v1/fin-plan/dictionaries/meta.

Добавление нового справочника = модель в db/models.py + миграция + запись здесь.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from db.models import Base, BudgetItem, Cfo, Currency, ScrapRate


@dataclass(frozen=True)
class FieldOption:
    value: str
    label: str


@dataclass(frozen=True)
class DictField:
    key: str
    label_ru: str
    type: str  # text | number | boolean | select
    required: bool = False
    help: str = ""
    options: list[FieldOption] = field(default_factory=list)
    # Границы числа (type="number"), включительные; None — границы нет.
    # Проверка на проводе: выход за границы → 422 (routers/dictionaries.py).
    min_value: Decimal | None = None
    max_value: Decimal | None = None


@dataclass(frozen=True)
class DictSpec:
    name: str          # ключ в URL
    title_ru: str
    model: type[Base]
    help: str
    fields: list[DictField]
    order_by: str = "code"

    def field_map(self) -> dict[str, DictField]:
        return {f.key: f for f in self.fields}


_ACTIVE = DictField(
    key="is_active",
    label_ru="Действует",
    type="boolean",
    help="Снимите флаг, чтобы скрыть запись из выбора, не удаляя историю.",
)

DICTIONARIES: list[DictSpec] = [
    DictSpec(
        name="cfo",
        title_ru="Центры финансовой ответственности",
        model=Cfo,
        help="Организационные единицы, на которые относятся плановые и фактические суммы.",
        fields=[
            DictField("code", "Код", "text", required=True, help="Уникальный код ЦФО."),
            DictField("name", "Наименование", "text", required=True),
            DictField(
                "parent_code",
                "Код родителя",
                "text",
                help="Код вышестоящего ЦФО. Пусто — верхний уровень.",
            ),
            _ACTIVE,
        ],
    ),
    DictSpec(
        name="budget-items",
        title_ru="Статьи бюджета",
        model=BudgetItem,
        help="Статьи доходов и расходов, по которым ведётся финансовый план.",
        fields=[
            DictField("code", "Код", "text", required=True, help="Уникальный код статьи."),
            DictField("name", "Наименование", "text", required=True),
            DictField(
                "kind",
                "Тип",
                "select",
                required=True,
                help="Доход увеличивает результат, расход — уменьшает.",
                options=[
                    FieldOption("income", "Доход"),
                    FieldOption("expense", "Расход"),
                ],
            ),
            DictField("group_name", "Группа", "text", help="Произвольная группировка для отчётов."),
            _ACTIVE,
        ],
    ),
    DictSpec(
        name="currencies",
        title_ru="Валюты",
        model=Currency,
        help="Валюты, в которых ведётся план. Код — трёхбуквенный ISO 4217.",
        fields=[
            DictField("code", "Код", "text", required=True, help="ISO 4217, например KZT."),
            DictField("name", "Наименование", "text", required=True),
            DictField("symbol", "Символ", "text", help="Например ₸."),
            _ACTIVE,
        ],
    ),
    DictSpec(
        name="scrap-rates",
        title_ru="Проценты планового брака",
        model=ScrapRate,
        help=(
            "Доля планового брака аналитической группы (033/REQ-3): без периода, "
            "одна строка на группу. Питает рабочее значение брака месяца среза "
            "слепка: max(факт, фактЗапуск × доля). Отсутствие записи — 0%."
        ),
        fields=[
            DictField(
                "analytic_group_code",
                "Код группы",
                "text",
                required=True,
                help="Код аналитической группы (зеркало источника), например 00001.",
            ),
            DictField(
                "rate",
                "Доля брака",
                "number",
                required=True,
                # 033/REQ-3 (review к.1): доля — строго 0..1; «5» вместо 0.05
                # уводила бы ПВ в минус, «abc» — 500 от MS SQL.
                min_value=Decimal(0),
                max_value=Decimal(1),
                help="ДОЛЯ, не проценты: 0.05 = 5%. Точность 0.0001, диапазон 0..1.",
            ),
        ],
        order_by="analytic_group_code",
    ),
]

DICT_REGISTRY: dict[str, DictSpec] = {d.name: d for d in DICTIONARIES}


def meta_payload() -> list[dict[str, Any]]:
    """Мета справочников в виде, который отдаётся фронтенду."""
    return [
        {
            "name": d.name,
            "title_ru": d.title_ru,
            "help": d.help,
            "fields": [
                {
                    "key": f.key,
                    "label_ru": f.label_ru,
                    "type": f.type,
                    "required": f.required,
                    "help": f.help,
                    "options": [{"value": o.value, "label": o.label} for o in f.options],
                }
                for f in d.fields
            ],
        }
        for d in DICTIONARIES
    ]

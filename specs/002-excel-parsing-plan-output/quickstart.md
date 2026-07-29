# Quickstart: парсер плана выпуска (F3)

```python
from app.planning.parser import parse_plan_output, ParsingError

with open("annual_plan.xlsx", "rb") as f:
    data = f.read()

try:
    rows, meta = parse_plan_output(
        data,
        plan_kind="Годовой",
        year=2026,
        source_file="annual_plan.xlsx",
    )
except ParsingError as exc:
    # exc.message / exc.sheet / exc.row / exc.column — понятная причина отказа
    raise

# rows: list[PlanOutputRow] — только листовые факты, без агрегатов
# meta: BatchMeta — param_year/param_plan_kind/as_of/source_file/row_count
```

F4 (следующий этап) берёт `rows`/`meta`, выполняет ссылочную валидацию (FK на 4 справочника
измерений) и пишет `load_batch` + `plan_output_fact` одной транзакцией.

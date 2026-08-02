# Quickstart — F4: запись плана в регистр

**Feature**: 003-zapis-plana-v-registr | **Date**: 2026-08-02

## 1. Загрузить план (развёрнутый контур)

```bash
curl -s -X POST "https://fin-plan.srv-services.darlok.ru/api/v1/fin-plan/plan-output/load" \
  -H "Authorization: Bearer $TOKEN" \
  -F "file=@ФинПланГод26.xlsx" \
  -F "year=2026" \
  -F "plan_kind=Годовой"
```

Оперативный файл с явной датой версии:

```bash
curl -s -X POST "https://fin-plan.srv-services.darlok.ru/api/v1/fin-plan/plan-output/load" \
  -H "Authorization: Bearer $TOKEN" \
  -F "file=@ФинПланОпер_21.07.xlsx" \
  -F "year=2026" -F "plan_kind=Оперативный" -F "as_of=2026-07-21"
```

Ответ `201` — сводка версии; ответ `400` — файл не принят, причина в `detail` (регистр не изменился).
Полный контракт — [contracts/load-endpoint-v1.md](contracts/load-endpoint-v1.md).

## 2. Проверить результат в БД (read-only)

```sql
-- последняя версия и её объём
SELECT TOP 5 id, loaded_at, loaded_by, source_file, param_year, param_plan_kind, as_of, row_count, status
FROM load_batch ORDER BY loaded_at DESC, id DESC;

-- сверка INV-A: row_count журнала == фактическое число строк
SELECT b.id, b.row_count, COUNT(f.id) AS facts
FROM load_batch b LEFT JOIN plan_output_fact f ON f.load_batch_id = b.id
GROUP BY b.id, b.row_count;

-- в регистре должен лежать КОД аналитической группы (00001…), а не метка
SELECT DISTINCT analytic_group_code FROM plan_output_fact;
```

## 3. Текущий план (правило контракта)

Правило `max(loaded_at)` живёт в коде: `src/app/planning/queries.py` →
`current_plan_statement()` (без параметров — фильтры накладывает вызывающий по колонкам
`plan_output_fact`). Эквивалент на SQL:

```sql
WITH ranked AS (
  SELECT f.*, ROW_NUMBER() OVER (
      PARTITION BY f.period, f.indicator_code, f.plan_kind_code, f.direction_code, f.analytic_group_code
      ORDER BY b.loaded_at DESC, b.id DESC) AS rn
  FROM plan_output_fact f JOIN load_batch b ON b.id = f.load_batch_id
)
SELECT * FROM ranked WHERE rn = 1;
```

## 4. Локальные проверки (docker на хосте недоступен)

venv с **пиннутыми версиями CI** (sqlalchemy 2.0.36 / ruff 0.7.1 / pytest 8.3.3 / alembic 1.13.3
+ `greenlet` вручную на Python 3.13):

```bash
python -m venv .venv-ci && .venv-ci/Scripts/python -m pip install -r requirements-dev.txt greenlet
```

```bash
.venv-ci/Scripts/python -m ruff check src tests migrations
```

```bash
.venv-ci/Scripts/python -m pytest -q
```

Кросс-диалектная проверка миграции (SQLite вместо MS SQL):

```bash
DATABASE_URL=sqlite:///./f4check.db .venv-ci/Scripts/python -m alembic upgrade head
```

```bash
DATABASE_URL=sqlite:///./f4check.db .venv-ci/Scripts/python -m alembic downgrade -1
```

```bash
DATABASE_URL=sqlite:///./f4check.db .venv-ci/Scripts/python -m alembic upgrade head
```

В контейнере (когда docker доступен) — как в `CLAUDE.md`:

```bash
docker compose -f docker-compose.dev.yml exec app pytest -q
```

## 5. Обновление golden-master

Эталоны — `tests/golden/write_payload_annual.json` и `write_payload_operational.json`. Они **не**
перегенерируются автоматически: расхождение = сигнал, что состав или значения записываемых данных
изменились. Порядок при осознанном изменении: изменить код → убедиться, что diff эталона именно тот,
что задуман → обновить файл эталона в том же MR с объяснением в описании (принцип III).

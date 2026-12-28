# Quickstart — ручная проверка пути записи публикации (039)

**Фича**: 039-capture-load-fast-executemany · **Дата**: 2026-12-28 · **Окно**: 037 (F21)

Контур с MS SQL (копии БД нет — В-1). Живую публикацию на бою проводит только владелец.

## 0. Предусловия

```bash
env -u PYTHONPATH .venv/bin/python -m pytest -q                 # зелёный, число = заморозка 037
env -u PYTHONPATH .venv/bin/python -m pytest -q -m slow          # зелёный на обоих положениях
env -u PYTHONPATH .venv/bin/python -m ruff check src tests      # чист
```

## 1. Старт с переключателем по умолчанию

```bash
# .env или окружение сервиса; CAPTURE_LOAD_WRITER не задана → fast_executemany
# в журнале старта / первой публикации: путь=fast_executemany
```

Опубликовать слепок `summary` (малый) скриптом:

```bash
export CAPTURE_LOAD_TOKEN=…   # JWT retail_users, claim fin_plan — не печатать
env -u PYTHONPATH .venv/bin/python scripts/measure-capture-load.py \
    --url http://127.0.0.1:8080/api/v1/fin-plan/capture/load --meta meta.json --rows rows.csv.gz
```

Ожидание: `201 created=True`, строка журнала `fin_plan.capture.writer` содержит
`путь=fast_executemany`, `длительность=…` .

## 2. Целость данных

Паспорт = заголовок версии = агрегат строк (как в приёмках F19/F20): `row_count`, четыре
контрольные суммы в `capture_batch` совпадают с `meta` и с `SUM(...)` по `capture_row`.

## 3. Откат переключателем

```bash
CAPTURE_LOAD_WRITER=insertmanyvalues  # + рестарт сервиса
```

Повторить публикацию другого слепка (новый `as_of`): `201`, в журнале
`путь=insertmanyvalues`, данные целы. На бою переменная попадает в контейнер только через
`render_env` (`.gitlab-ci.yml`) — строка в `docs/backlog.md`.

## 4. Отказ старта на неверном значении

```bash
CAPTURE_LOAD_WRITER=bogus env -u PYTHONPATH .venv/bin/python -c 'from app.config import get_settings; get_settings()'
# pydantic ValidationError: capture_load_writer … input_value='bogus'
```

## 5. Замер для планирующего чата

Три зерна (`summary`, `sales`, `balances`) — elapsed скрипта и `длительность` журнала; разница —
лаг «коммит → конец ответа». Числа передаются планирующему чату; «balances ≤ 2 мин» — цель.

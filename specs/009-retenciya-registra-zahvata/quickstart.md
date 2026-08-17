# Quickstart: ретенция и удаление версий регистра захвата

**Фича**: `009-retenciya-registra-zahvata` | **Дата**: 2026-08-17

Как проверить фичу локально и как провести приёмку на развёрнутом контуре.

---

## 1. Локальные проверки (docker недоступен → `.venv` с версиями CI)

В `.venv` стоят те же версии, что в CI: `sqlalchemy 2.0.36`, `alembic 1.13.3`, `pytest 8.3.3`,
`ruff 0.7.1`, `greenlet`.

```bash
.venv/Scripts/python.exe -m pytest -q
```

```bash
.venv/Scripts/python.exe -m ruff check src tests
```

Нагрузочная проверка чанкованного удаления (объём, сопоставимый с недельной версией) идёт под
маркером `slow` и в обычный прогон не входит:

```bash
.venv/Scripts/python.exe -m pytest -q -m slow tests/test_capture_purge_volume.py
```

⚠️ **Что зелёный прогон на встраиваемой БД НЕ доказывает**: эскалацию блокировок и рост журнала
транзакций MS SQL SQLite не воспроизводит. Проверки подтверждают **полноту** удаления (ни одной
остаточной строки) и **порционность** (число выполненных `DELETE` соответствует размеру порции).
Поведение целевой СУБД под блокировками подтверждается только замером на развёрнутом контуре.

Миграция вперёд-назад-вперёд:

```bash
.venv/Scripts/python.exe -m pytest -q tests/test_migration_0005_purge.py
```

---

## 2. Приёмка на развёрнутом контуре

Порядок обязателен: **сначала сухой прогон, потом реальный**. Иначе первый живой запуск удаления
непредсказуем.

### 2.1. Снимок состояния «до»

Через read-only доступ к БД:

```sql
SELECT grain, status, COUNT(*) AS versions, SUM(row_count) AS declared_rows
FROM capture_batch GROUP BY grain, status;

SELECT capture_id, COUNT(*) AS actual_rows FROM capture_row GROUP BY capture_id ORDER BY capture_id;

-- пиннинг: ожидается 0 (выходной путь ещё не заполняет capture_id — этап 3 владельца)
SELECT COUNT(*) FROM load_batch WHERE capture_id IS NOT NULL;

-- FK на месте (вторая линия защиты запиненных версий)
SELECT name FROM sys.foreign_keys WHERE name = 'fk_load_batch_capture';
```

### 2.2. Сухой прогон ретенции — ничего не должно измениться

```bash
curl -X POST https://fin-plan.srv-services.darlok.ru/api/v1/fin-plan/capture/retention \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" -d '{}'
```

Ожидается `mode: "dry"`. При лимитах по умолчанию (60/6) и пяти версиях в регистре `items` пуст:
за лимит не вышла ни одна версия — **именно поэтому синтетические захваты и не удалятся сами**.

Повторить §2.1 и убедиться, что числа совпали с точностью до строки.

### 2.3. Предпросмотр удаления синтетических версий

Пять захватов приёмки F8.1: `1`, `2`, `9` (суточные), `10`, `11` (недельные), 200 915 строк.

```bash
for id in 1 2 9 10 11; do
  curl -X DELETE "https://…/capture/batches/$id" -H "Authorization: Bearer $TOKEN"
done
```

Без `confirm=true` это **предпросмотр**: `mode: "dry"`, `action: "candidate"`. Сверить `rows_planned`
с `actual_rows` из §2.1.

### 2.4. Реальное удаление

```bash
for id in 1 2 9 10 11; do
  curl -X DELETE "https://…/capture/batches/$id?confirm=true" -H "Authorization: Bearer $TOKEN"
done
```

Ожидается `mode: "real"`, `action: "version_deleted"`, `rows_deleted == rows_planned`.

### 2.5. Проверки «после»

```sql
-- регистр пуст
SELECT COUNT(*) FROM capture_batch;                       -- ожидается 0
SELECT COUNT(*) FROM capture_row;                          -- ожидается 0

-- журнал удалений: 5 позиций version_deleted + предпросмотры
SELECT r.run_id, r.operation, r.mode, r.requested_by, r.started_at, r.finished_at,
       r.versions_purged, r.rows_deleted
FROM capture_purge_run r ORDER BY r.run_id;

SELECT capture_id, action, grain, as_of, fingerprint, row_count,
       checksum_qty_pcs, checksum_mass_g, rows_planned, rows_deleted
FROM capture_purge_item ORDER BY run_id, capture_id;

-- незавершённых прогонов нет
SELECT COUNT(*) FROM capture_purge_run WHERE finished_at IS NULL;   -- ожидается 0
```

Сохранённые в журнале характеристики удалённых версий должны совпасть со снимком §2.1 — это
единственный оставшийся след того, что версии существовали.

### 2.6. Главная проверка потребителя

```bash
curl "https://…/capture/batches?grain=detail&limit=1" -H "Authorization: Bearer $TOKEN"
```

Ожидается `total: 0`, `items: []` — **синтетический набор на 150 тыс. строк больше не является
«последней detail»**. Это и есть цель §2 фичи: до первой реальной публикации потребитель не получит
тестовые данные.

---

### 2.7. Правило для тех, кто читает регистр напрямую SQL

Запросы выше — **административные**, они сознательно смотрят на состояние. Но потребитель, читающий
данные захвата через read-only доступ, обязан фильтровать по состоянию версии:

```sql
SELECT r.* FROM capture_row r
JOIN capture_batch b ON b.capture_id = r.capture_id
WHERE b.capture_id = @capture_id AND b.status = 'accepted';
```

Гарантия «неполный набор строк не наблюдаем» обеспечивается **эндпоинтом**, который скрывает строки
очищаемой версии; прямой `SELECT` из `capture_row` во время очистки увидит часть строк. Правило
записано в контракте правила удаления §3.1 «Читателям уровня БД» — оно добавлено по замечанию ревью, потому что без него
гарантия существовала бы только для одного из двух путей чтения.

## 3. Чего на боевом контуре проверить НЕЛЬЗЯ

**Пиннинг.** `load_batch.capture_id` везде NULL — выходной путь его пока не заполняет (этап 3
владельца). На бою подтверждается только «запиненных версий нет, поэтому ничего не удерживается».
Работоспособность защиты доказывают автотесты на подготовленном состоянии плюс SQL-ассерция наличия
FK `fk_load_batch_capture`. Живой сценарий появится вместе с этапом 3, и до тех пор пиннинг **не
считается проверенным на бою**.

**Поведение MS SQL под блокировками при чанкованном удалении.** См. предупреждение в §1.

---

## 4. Порядок отката

1. `POST /capture/retention` без `confirm` безопасен всегда — откатывать нечего.
2. Реальное удаление **необратимо**: восстановление только из резервной копии БД, силами
   администратора. Поэтому §2.2 и §2.3 не пропускаются.
3. Откат схемы: `alembic downgrade 0004_capture_register` снимает `rows_purged_at` и обе таблицы
   журнала. Уже удалённые строки он не восстанавливает — откат схемы не является откатом данных.

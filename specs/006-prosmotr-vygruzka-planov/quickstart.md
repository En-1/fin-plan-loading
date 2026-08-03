# Quickstart — F7.1: просмотр и выгрузка загруженных планов

**Feature**: 006-prosmotr-vygruzka-planov | **Date**: 2026-08-03

## 1. Backend: три новых GET

```bash
curl -s "https://fin-plan.srv-services.darlok.ru/api/v1/fin-plan/plan-output/batches?limit=3" \
  -H "Authorization: Bearer $TOKEN"
# → {"batches": [{"id": 3, ...}, {"id": 2, ...}, {"id": 1, ...}]}

curl -s "https://fin-plan.srv-services.darlok.ru/api/v1/fin-plan/plan-output/batches/rows?batch_ids=3,2,1&limit=50&offset=0" \
  -H "Authorization: Bearer $TOKEN"
# → {"total": 864, "limit": 50, "offset": 0, "items": [...]}

curl -s "https://fin-plan.srv-services.darlok.ru/api/v1/fin-plan/plan-output/batches/export?batch_ids=3,2,1" \
  -H "Authorization: Bearer $TOKEN" -o plans.xlsx
# → файл .xlsx с 864 строками (батчи 1+2+3 из памяти планирования: 420+24+420)
```

Полные контракты — `contracts/batches-endpoint-v1.md`, `contracts/batches-rows-endpoint-v1.md`,
`contracts/batches-export-endpoint-v1.md`. `/load` и `/reconcile` не меняются.

## 2. Прочитать ответ

- `GET /batches` — сводки версий, порядок `loaded_at DESC`. Возвращает МЕНЬШЕ, чем `limit`, если
  версий в системе меньше — это не ошибка.
- `GET /batches/rows` — `batch_ids` ОБЯЗАТЕЛЬНЫ и должны быть теми же, что вернул `/batches`
  (закреплены на клиенте, не резолвятся повторно — `research.md` R4). `total` — сумма строк всех
  указанных версий, не текущей страницы.
- `GET /batches/export` — тот же набор строк без пагинации, файлом; `Content-Disposition` содержит
  дату формирования.

## 3. Backend: локальные проверки (docker на хосте недоступен, как в F3–F7)

```bash
python -m venv .venv-ci && .venv-ci/Scripts/python -m pip install -r requirements-dev.txt greenlet
```

```bash
.venv-ci/Scripts/python -m ruff check src tests
```

```bash
.venv-ci/Scripts/python -m pytest -q
```

## 4. Frontend: сборка и типы

```bash
cd web && npm run build
```

## 5. Frontend: ручная проверка в браузере (сценарии US1–US3 спеки)

```bash
cd web && npm run dev
```

Открыть `/plans`:

1. **US1**: по умолчанию N=1 — видна сводка последней версии и таблица её строк (аналитическая
   группа — по наименованию). Переключить N на 2 или 3 — сводки и таблица обновляются, видно, к
   какой версии/дате загрузки относится каждая строка.
2. **US2**: нажать «Скачать» — файл `.xlsx` содержит ВСЕ строки выбранных версий, а не только
   текущую страницу таблицы; открыть в Excel/LibreOffice — кириллица не искажена.
3. **US3**: при N=2 или 3 (суммарно больше страницы) — таблица показывает навигацию по страницам;
   переключение страницы не перезапрашивает сводки версий.
4. **Пустое состояние**: (если тестировать на пустой БД) — явное сообщение «загрузок нет», а не
   пустая таблица.
5. **401**: истёкший токен на любом из трёх вызовов — редирект на `/login`.

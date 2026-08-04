# Quickstart — F7.2: шаблоны загрузки и фильтры просмотра

**Feature**: 007-shablony-i-filtry | **Date**: 2026-08-03

## 1. Backend: шаблон + round-trip вручную

```bash
curl -s "https://fin-plan.srv-services.darlok.ru/api/v1/fin-plan/plan-output/template?plan_kind=Оперативный" \
  -H "Authorization: Bearer $TOKEN" -o shablon.xlsx
# Открыть в Excel, заполнить пару ячеек массой, сохранить, затем:
curl -s -X POST ".../plan-output/load" -H "Authorization: Bearer $TOKEN" \
  -F "file=@shablon.xlsx" -F "year=2026" -F "plan_kind=Оперативный"
# → 201, без отказа по подписи измерения
```

Полные контракты — `contracts/template-endpoint-v1.md`, `contracts/batches-filters-v1.md`.

## 2. Backend: фильтры

```bash
curl -s ".../plan-output/batches?limit=2&plan_kind=Годовой" -H "Authorization: Bearer $TOKEN"
curl -s ".../plan-output/batches/rows?batch_ids=4,3&indicator_code=План+выпуска&limit=50" \
  -H "Authorization: Bearer $TOKEN"
```

## 3. Backend: локальные проверки (docker недоступен, как в F3–F7.1)

```bash
.venv-ci/Scripts/python -m ruff check src tests
.venv-ci/Scripts/python -m pytest -q
```

## 4. Frontend: сборка

```bash
cd web && npm run build
```

## 5. Frontend: ручная проверка в браузере (сценарии US1–US3 спеки)

1. **US1**: страница загрузки открывается с видом плана «Оперативный» по умолчанию; кнопка
   «Скачать шаблон» отдаёт файл под выбранный вид плана; заполненный шаблон грузится без отказа.
2. **US2**: на странице «Загруженные планы» выбрать фильтр «Вид плана» — сводки и таблица сужаются
   до этого вида; «последние N» считаются среди подходящих версий; то же для «Показатель»; файл
   скачивания соответствует применённым фильтрам.
3. **US3**: колонка «Дата загрузки» в таблице — без времени; в сводке по версии — с временем;
   файл выгрузки — колонка даты без времени даже после смены формата ячейки в Excel.
4. **401** на любом из эндпоинтов — редирект на `/login` (как и раньше).

# Implementation Plan: Веб-интерфейс загрузки и сверки плана выпуска

**Branch**: `005-veb-zagruzka-plana` | **Date**: 2026-08-03 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/005-veb-zagruzka-plana/spec.md`

## Summary

Страница «Загрузка плана» в существующем SPA (`web/`): форма (файл `.xlsx`, год, вид плана, `as_of`)
вызывает `POST /plan-output/load`, при успехе автоматически (без действия оператора) вызывает
`POST /plan-output/reconcile` тем же файлом и полученным `load_batch_id`, показывает сводку версии
и отчёт сверки (свёрнутая сводка контрольных сумм + построчные расхождения). Оба эндпоинта уже
существуют и не меняются (F4/F5). Единственное изменение backend — новый read-only
`GET /plan-output/dictionaries`, отдающий значения плановых справочников для списка «вид плана» в
форме; схема БД, миграции, писатель и сверщик не трогаются.

## Technical Context

**Language/Version**: Python 3.12 (backend, без изменений) / TypeScript 5.6 + React 18 (frontend,
без изменений) — стек зафиксирован скелетом (`docs/skeleton-map.md`).

**Primary Dependencies**: backend — FastAPI + SQLAlchemy async (тот же роутер `plan_output`, тот
же `get_session`); frontend — Mantine 7, `react-router-dom` 6, `@mantine/notifications` (все уже в
`web/package.json`). Новых зависимостей **не вводим** — поле `as_of` реализуется нативным
`<input type="date">` (см. `research.md`, решение R1).

**Storage**: `app_fin_plan_db` (MS SQL) — новый эндпоинт только ЧИТАЕТ `dict_plan_kind`,
`dict_plan_direction`, `dict_plan_indicator`, `dict_analytic_group` (уже существуют, миграция
`0002`/`0003`). Ни одной новой таблицы или столбца.

**Testing**: backend — pytest (паттерн `tests/conftest.py`: `client`/`planning_client` +
`auth_headers`), обязателен для нового GET. Frontend — `npm run build` (`tsc --noEmit && vite
build`) как проверка типов и сборки + ручная проверка в браузере (Playwright/vitest/RTL **не
вводим** в этом этапе — см. `research.md`, решение R2).

**Target Platform**: тот же контур сервиса (`https://fin-plan.srv-services.darlok.ru`), SPA
отдаётся FastAPI (`app/main.py::_mount_web_ui`) — без изменений механизма раздачи.

**Project Type**: web-приложение (единый репозиторий: backend `src/`, frontend `web/`) — не
меняется.

**Performance Goals**: загрузка + автосверка одного годового файла (~420 строк регистра, ~204
контрольные суммы) укладывается в несколько секунд ожидания на стороне оператора (эмпирика реальных
прогонов F4/F5, `docs/roadmap.md`); интерфейс не блокируется дольше времени ответа backend.

**Constraints**: не менять схему БД/миграции (принцип V); не менять `src/app/planning/{parser,
writer,queries,reconciliation}.py` (парсер/писатель/сверщик — вне скоупа); новый GET — read-only,
без побочных эффектов; плановые справочники НЕ добавляются в CRUD-реестр `DICTIONARIES`
(`dictionaries_meta.py`) — решение оператора F7 (роадмап), чтобы не открыть ручную правку зеркала
`dict_analytic_group` и справочников, меняемых только миграцией.

**Scale/Scope**: один новый backend-эндпоинт (4 списка ≤ ~20 строк каждый), одна новая страница
SPA, две точки правки существующих файлов (`App.tsx` — запись в `NAV`, `api.ts` — multipart-хелпер +
клиентские функции). Остальные страницы и разделы не меняются.

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Принцип | Проверка | Вывод |
|---|---|---|
| I. Схема master-data — контракт | Новый GET отдаёт только `code`/`name`/`is_active` из **существующих** справочников, ничего не меняет и не добавляет полей | ✅ Соответствует |
| II. Единый путь записи; read-only чтение | Новый эндпоинт — GET, не пишет. Запись остаётся только через `/plan-output/load` (без изменений) | ✅ Соответствует |
| III. Безопасность записи | Не применимо — этот этап не добавляет и не меняет ни одного write-пути | ✅ N/A |
| IV. Загрузка сверяется с источником | Фронтенд теперь **всегда** вызывает сверку сразу после загрузки — прямая реализация принципа в UI, а не отступление от него | ✅ Усиливает соответствие |
| V. Схема — только миграцией | Ни одной миграции, ни одного изменения `db/models.py` в этом этапе | ✅ Соответствует |
| VI. Идентичность/защита по умолчанию | Новый маршрут добавляется в роутер `plan_output`, уже защищённый на уровне `app.main` (`dependencies=[Depends(current_user)]`) — по умолчанию закрыт | ✅ Соответствует |
| VII. Секретов нет | Изменения не касаются секретов/конфигурации | ✅ N/A |

Нарушений нет → `Complexity Tracking` не заполняется.

## Project Structure

### Documentation (this feature)

```text
specs/005-veb-zagruzka-plana/
├── plan.md              # этот файл
├── research.md          # Phase 0
├── data-model.md         # Phase 1
├── quickstart.md         # Phase 1
├── contracts/
│   └── dictionaries-endpoint-v1.md   # Phase 1 — новый контракт GET
└── tasks.md              # Phase 2 (/speckit-tasks)
```

### Source Code (repository root)

```text
src/
├── app/
│   ├── routers/
│   │   └── plan_output.py        # + GET /dictionaries (тот же роутер, тот же гард)
│   └── planning/
│       └── queries.py             # + функция чтения справочников (read-only, без записи)
└── db/
    └── models.py                  # без изменений — переиспользуем PlanKind/PlanDirection/
                                    #   PlanIndicator/AnalyticGroup

web/
└── src/
    ├── App.tsx                    # + одна запись в реестре NAV: "/plan-load"
    ├── api.ts                     # + multipart-хелпер, apiGetPlanDictionaries,
    │                               #   apiLoadPlanOutput, apiReconcilePlanOutput
    └── pages/
        └── PlanLoadPage.tsx        # новая страница (форма + сводка + отчёт сверки)

tests/
└── test_plan_output_dictionaries.py   # новый — pytest на GET /dictionaries
```

**Structure Decision**: используется существующая раскладка (backend `src/`, frontend `web/`,
тесты backend в `tests/`) без новых верхнеуровневых директорий. Новая логика backend — тонкая
read-only ветка в уже существующем роутере `plan_output` и пакете `planning` (никакой новой
структуры пакетов не требуется, т.к. это чтение 4 маленьких справочников, а не доменная логика).
Новая логика frontend — одна страница + минимальные добавления в общие `App.tsx`/`api.ts`, по
образцу `DictsPage.tsx`.

## Complexity Tracking

*Не заполняется — нарушений конституции нет.*

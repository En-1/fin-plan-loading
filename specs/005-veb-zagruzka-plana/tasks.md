# Tasks: Веб-интерфейс загрузки и сверки плана выпуска

**Input**: Design documents from `specs/005-veb-zagruzka-plana/`

**Prerequisites**: plan.md, spec.md, research.md, data-model.md, contracts/dictionaries-endpoint-v1.md, quickstart.md

**Tests**: backend-тест на новый GET — обязателен (см. `plan.md`/CLAUDE.md). Автоматические тесты
фронтенда НЕ вводятся в этом этапе (`research.md`, решение R2) — проверка фронтенда — `npm run
build` + ручной сценарий по `quickstart.md`.

**Organization**: задачи сгруппированы по историям из `spec.md` (US1 P1, US2 P2, US3 P3). Все три
истории работают над ОДНОЙ страницей (`PlanLoadPage.tsx`) слоями — сначала happy path, потом
обработка ошибок, потом детализация отчёта; каждый слой самостоятельно проверяем в браузере.

**Setup**: отдельной фазы инициализации нет — проект (backend `src/`, frontend `web/`) уже
существует и не меняет зависимости (`research.md`, решения R1/R2). Работа начинается с
Foundational.

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: общая инфраструктура, без которой ни один пользовательский сценарий не заработает —
backend-эндпоинт справочников и клиентская обвязка для трёх существующих эндпоинтов.

**⚠️ CRITICAL**: истории US1–US3 не начинать до завершения этой фазы.

- [X] T001 [P] Добавить функцию чтения плановых справочников в `src/app/planning/queries.py`:
      `SELECT code, name, is_active` из `PlanKind`, `PlanDirection`, `PlanIndicator`,
      `AnalyticGroup` (`db/models.py`, без изменений моделей), `ORDER BY code` для каждого списка;
      форма результата — `PlanDictionariesResponse` из `data-model.md` §1.
- [X] T002 Добавить маршрут `GET /dictionaries` в `src/app/routers/plan_output.py` (тот же роутер,
      что `/load` и `/reconcile`, гард уже навешен на уровне `app/main.py`): вызывает функцию из
      T001, сериализует по контракту `contracts/dictionaries-endpoint-v1.md`. Зависит от T001.
- [X] T003 [P] Добавить `tests/test_plan_output_dictionaries.py`: 200 с четырьмя ключами
      (`plan_kind`/`direction`/`indicator`/`analytic_group`), каждый элемент — только
      `code`/`name`/`is_active`; 401 без токена — по образцу `tests/test_dictionaries.py` и
      фикстур `planning_client`/`auth_headers` из `tests/conftest.py`.
- [X] T004 [P] Добавить в `web/src/api.ts`: multipart-хелпер (`FormData`, без ручного
      `Content-Type`, `Authorization` как в `authHeaders`, разбор ответа через существующий
      `handleResponse`), типы `PlanDictItem`/`PlanDictionaries`/`PlanLoadResult`/
      `ReconcileReport`/`RowDiscrepancy`/`AggregateCheck` (`data-model.md` §1–2) и функции
      `getPlanDictionaries()`, `loadPlanOutput(form)`, `reconcilePlanOutput(file, loadBatchId)`.
- [X] T005 Зарегистрировать раздел в `web/src/App.tsx`: запись `{ path: "/plan-load", label:
      "Загрузка плана", element: <PlanLoadPage /> }` в реестре `NAV`; создать
      `web/src/pages/PlanLoadPage.tsx` с компонентом-заглушкой (например, заголовок раздела), чтобы
      маршрут был рабочим и `npm run build` проходил уже на этом шаге. Зависит от T004 (типы).

**Checkpoint**: `GET /dictionaries` отдаёт 4 списка (T001–T003 покрыты pytest); раздел «Загрузка
плана» открывается из меню и виден в навигации (T005); `web/src/api.ts` готов к использованию
историями US1–US3.

---

## Phase 3: User Story 1 - Загрузить план и сразу увидеть сверку (Priority: P1) 🎯 MVP

**Goal**: форма → загрузка новой версии → автоматическая сверка тем же файлом → сводка версии и
базовый статус сверки, без ухода со страницы.

**Independent Test**: открыть `/plan-load`, отправить корректный `.xlsx` с корректными
параметрами — увидеть сводку загруженной версии и статус сверки без дополнительных действий
(`quickstart.md`, сценарий 1).

### Implementation for User Story 1

- [X] T006 [US1] В `web/src/pages/PlanLoadPage.tsx`: форма полей — файл (`FileInput`, Mantine 7,
      accept `.xlsx`), год (`NumberInput`, по умолчанию — текущий год), вид плана (`Select`, данные
      из `getPlanDictionaries().plan_kind`, по умолчанию — первое активное значение), дата версии
      (`TextInput type="date"` — решение `research.md` R1, без `@mantine/dates`). Состояние формы —
      `FormState` из `data-model.md` §2.
- [X] T007 [US1] В `web/src/pages/PlanLoadPage.tsx`: обработчик отправки — не отправлять запрос
      без файла (FR-004); при валидной форме вызвать `loadPlanOutput`, при успехе сохранить
      `LoadResult` и СРАЗУ вызвать `reconcilePlanOutput` тем же файлом и полученным
      `load_batch_id` (FR-005), сохранить `ReconcileReport`. Управление стадиями `FlowStage`
      (`data-model.md` §2: `idle → loading → reconciling → done`). Зависит от T004, T006.
- [X] T008 [US1] В `web/src/pages/PlanLoadPage.tsx`: отобразить сводку загруженной версии
      (`load_batch_id`, `row_count`, `loaded_at`, `as_of`) и статус сверки (`match` /
      `discrepancies_found`) после стадии `done` (FR-006). Зависит от T007.
- [X] T009 [US1] В `web/src/pages/PlanLoadPage.tsx`: индикатор ожидания и блокировка кнопки
      «Загрузить» на стадиях `loading`/`reconciling` (FR-011). Зависит от T007.

**Checkpoint**: US1 работает самостоятельно — happy path проверяется вручную (`quickstart.md`,
сценарий 1 и 4).

---

## Phase 4: User Story 2 - Понять и исправить причину отказа (Priority: P2)

**Goal**: понятные причины отказа и без потери введённых данных формы — и по некорректной форме, и
по отклонённому файлу, и при отказе сверки после успешной загрузки.

**Independent Test**: отправить форму без файла, с годом вне диапазона и с файлом, отклоняемым по
содержимому (неизвестная аналитическая группа) — в каждом случае видна понятная причина, форма не
сброшена (`quickstart.md`, сценарий 2).

### Implementation for User Story 2

- [X] T010 [US2] В `web/src/pages/PlanLoadPage.tsx`: клиентская проверка перед отправкой — файл
      обязателен, год — число в допустимом диапазоне; при нарушении не отправлять запрос и
      подсветить конкретное поле (FR-004, FR-010). Зависит от T006.
- [X] T011 [US2] В `web/src/pages/PlanLoadPage.tsx`: обработка отказа `POST /load` — `400` показать
      `detail` целиком (сообщение уже содержит лист/строку/столбец), `422` разобрать по полю формы
      если сервер это позволяет; значения формы (кроме файла) сохраняются после отказа (FR-009).
      Зависит от T007.
- [X] T012 [US2] В `web/src/pages/PlanLoadPage.tsx`: обработка отказа `POST /reconcile` ПОСЛЕ
      успешного `/load` (edge case спеки) — показать `LoadResult` как завершённый и отдельно
      сообщить, что сверка не выполнена и почему, не теряя сводку загрузки. Зависит от T007.
- [X] T013 [US2] Проверить (и при необходимости доработать) multipart-хелпер из `web/src/api.ts`
      (T004): истечение сессии (`401`) на вызовах `/load` и `/reconcile` должно уходить через тот
      же централизованный `handleResponse` → редирект на `/login`, как в остальных разделах
      (FR-012).

**Checkpoint**: US1 и US2 работают вместе — негативные сценарии проверены вручную
(`quickstart.md`, сценарий 2).

---

## Phase 5: User Story 3 - Изучить детальный отчёт сверки (Priority: P3)

**Goal**: построчные расхождения с точными координатами и контрольные суммы, свёрнутые в сводку
по умолчанию, с проверками вне допуска на виду.

**Independent Test**: получить отчёт сверки с построчными расхождениями и большим числом
контрольных сумм — расхождения видны сразу, контрольные суммы свёрнуты в сводку с возможностью
развернуть, проверки вне допуска видны без разворачивания (`quickstart.md`, сценарий 3).

### Implementation for User Story 3

- [X] T014 [US3] В `web/src/pages/PlanLoadPage.tsx`: таблица `row_discrepancies` — лист, строка,
      столбец, период, направление, аналитическая группа, ожидаемое/фактическое значение, разница
      (FR-007). Зависит от T008.
- [X] T015 [US3] В `web/src/pages/PlanLoadPage.tsx`: сводка `aggregate_checks` по умолчанию —
      «выполнено N, вне допуска M» (Mantine `Text`/`Badge`); полный список — в разворачиваемом
      блоке (`Accordion`/`Collapse`); проверки с `within_tolerance = false` показаны ВСЕГДА, вне
      свёрнутого блока (FR-008). Зависит от T008.
- [X] T016 [US3] В `web/src/pages/PlanLoadPage.tsx`: пустой список `aggregate_checks` (типично для
      оперативного плана) — показать «0 контрольных сумм», а не пустой/подозрительный экран (edge
      case спеки). Зависит от T015.

**Checkpoint**: все три истории работают вместе — полный отчёт проверен вручную на реальном
годовом файле (`quickstart.md`, сценарий 3).

---

## Final Phase: Polish & Cross-Cutting Concerns

- [X] T017 [P] Backend: `ruff check src tests` и `pytest -q` зелёные на всём наборе (не только
      новый тест из T003) — команды venv из `quickstart.md` §2.
- [X] T018 Frontend: `cd web && npm run build` (`tsc --noEmit && vite build`) проходит без ошибок.
- [X] T019 Вручную пройти все сценарии `quickstart.md` §4 (US1–US3, индикатор ожидания, истечение
      сессии) в браузере (`npm run dev`) перед `/speckit-verify`.

---

## Dependencies & Execution Order

### Phase Dependencies

- **Foundational (Phase 2)**: без зависимостей на другие фазы — блокирует ВСЕ истории.
- **US1 (Phase 3)**: зависит от Foundational; MVP-срез.
- **US2 (Phase 4)**: зависит от Foundational и от кода US1 (расширяет обработчик отправки из T007)
  — не является независимой по коду (общий файл `PlanLoadPage.tsx`), но независимо проверяема
  (свой набор сценариев).
- **US3 (Phase 5)**: зависит от Foundational и от отображения отчёта из US1 (T008) — расширяет тот
  же экран, независимо проверяема.
- **Polish (Final Phase)**: после того как желаемые истории реализованы (для этого этапа — все
  три, US1–US3, входят в объём спеки).

### Parallel Opportunities

- T001 и T003 и T004 — разные файлы, могут выполняться параллельно (T002 зависит от T001, T005 —
  от T004).
- T017 (backend) не зависит от T018 (frontend) — параллельно.

---

## Implementation Strategy

### MVP First (User Story 1)

1. Phase 2: Foundational.
2. Phase 3: User Story 1 — happy path загрузки и автосверки.
3. **Проверить**: `quickstart.md` сценарий 1 — загрузка реального файла показывает сводку и
   базовый статус сверки без ухода со страницы.

### Incremental Delivery

1. Foundational → Foundation ready.
2. + US1 → happy path работает (MVP).
3. + US2 → отказы дают понятную причину, форма не теряет данные.
4. + US3 → полный отчёт сверки читаем на реальных объёмах (сотни контрольных сумм).
5. Polish → линтер/тесты/сборка зелёные, ручной прогон пройден → `/speckit-verify`.

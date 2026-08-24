# Implementation Plan: F9.3 — Интерфейс: меры, вид договора и показатель в таблице, выгрузке и форме

**Branch**: `main` (форк `origin`) | **Date**: 2026-08-24 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/012-interfeys-mery-vid-dogovora/spec.md`

## Summary

Хранилище и разбор Excel (F9.1/F9.2) уже понимают шесть измерений и четыре меры для четырёх
показателей плана — интерфейс (JSON-API и SPA) до сих пор показывает только «План выпуска» и меру
«масса». Задача — довести чтение и представление до состояния хранилища: аддитивно расширить пять
существующих ответов API (`/dictionaries`, `/batches`, `/batches/rows`, `/batches/export`, `/load`)
и четыре компонента SPA (форма загрузки, таблица строк, выгрузка, отчёт сверки), не трогая ни
схему БД, ни разбор файлов, ни правила сверки, ни один существующий эндпоинт целиком (только
добавление полей/параметров).

Технический подход в одном абзаце: правило «какие меры показывать» реализуется ОДИН раз как
алгоритм (не как данные — данные уже есть в `plan_indicator_measure`/`dict_plan_measure`), но
ДВАЖДЫ как код — в `app/planning/queries.py::select_measure_columns` (для выгрузки, вызывается
роутером) и в новом чистом модуле `web/src/planColumns.ts::measureColumnsForIndicators` (для
таблицы, вызывается компонентом); обе реализации читают ОДИН И ТОТ ЖЕ снимок словарей
`measure`/`indicator_measure`, полученный из `/dictionaries`, и ни одна не проверяет имя
показателя. Показатель версии в `/batches` выводится из строк регистра новым запросом
`queries.batch_indicators()` (тем же приёмом, что `reconciliation._batch_indicator`, но терпимее к
неоднозначности — список, не исключение). Единственное новое прикладное поле —
`writer.LoadResult.negative_margin_rows` (аддитивное, с дефолтом), донесённое от уже существующего
`WritePayload.negative_margin_rows` до тела ответа `/load`. Для фронтенда единственная новая
инфраструктура — тест на подмену объявления мер (некритерий 6 task-spec) запускается встроенным
`node --test` без установки тестового фреймворка (research.md R5) — сегодня в `web/` тестов нет
вовсе, и вводить vitest/jest ради одного файла было бы архитектурой сверх необходимого.

## Technical Context

**Language/Version**: Python 3.13 (контейнер), проверки — локальный venv с версиями CI; TypeScript
5.6 / React 18 (SPA, без изменений версии)

**Primary Dependencies**: FastAPI, SQLAlchemy 2.0.36 (`queries.py`, без изменений набора
зависимостей), openpyxl 3.1.5 (`export.py`); фронтенд — Mantine 7, без новых npm-пакетов
(research.md R5: тест на встроенном `node:test`, не на новом фреймворке)

**Storage**: MS SQL `app_fin_plan_db` (боевой контур); SQLite — только тесты. Схема НЕ меняется —
миграций в этой фиче нет и не может появиться (см. Constraints спецификации)

**Testing**: pytest (бэкенд, новые unit-тесты `select_measure_columns`/`batch_indicators` и
интеграционные на расширенные ответы `/dictionaries`, `/batches`, `/batches/rows`,
`/batches/export`, `/load`); `node --test` на `web/src/planColumns.ts` (чистая функция, без DOM);
`npm run build` — типы и сборка SPA (не поведение)

**Target Platform**: Linux-контейнер сервиса (бэкенд); браузер оператора (SPA); БД не затронута

**Project Type**: web-service (FastAPI) + SPA (Vite/React) — структура каталогов не меняется, новых
модулей верхнего уровня не появляется, кроме одного чистого TS-модуля `web/src/planColumns.ts`

**Performance Goals**: не применимо — задача не меняет объём данных на запрос (`/batches/rows` уже
постранично, `/batches/export` уже отдаёт полный набор без пагинации); три новых поля на строку не
меняют порядок величины ответа

**Constraints**: докера нет → проверки в venv с пиннутыми версиями CI; реальные файлы оператора
(`U:\ФинПланГод26_*.xlsx`) не коммитятся — раунд-трип на них выполняется на приёмке, не в pytest;
миграций быть не должно вовсе — появление такой потребности означает выход за границы задачи

**Scale/Scope**: 5 расширяемых JSON-ответов, 2 изменяемых страницы SPA (`PlanLoadPage.tsx`,
`PlansPage.tsx`) + отчёт сверки (`ReconcileReportView` в том же файле), 1 новый чистый TS-модуль,
2 новые функции в `queries.py`, 1 новое поле в `writer.LoadResult`, 0 изменений схемы БД

## Constitution Check

*GATE: пройден до Phase 0, перепроверен после Phase 1.*

| Принцип | Требование | Как соблюдается |
|---|---|---|
| **I. Схема — контракт** | ломающее изменение регистра — MAJOR с уведомлением | Схема НЕ меняется вовсе; `register-contract.md` (v1.3.0) не трогается — эта задача не про регистр, а про JSON-API поверх уже принятой схемы. Новые поля ответов API — не измерения/ресурсы БД, версионированию SemVer контракта регистра не подлежат (см. `contracts/api-additions.md`, преамбула) |
| **I. Переиспользование полей** | новое поле — только с обоснованием | Все новые ПОЛЯ ОТВЕТА — вывод уже существующих данных (`indicator_codes` из строк регистра, меры из уже существующих колонок `plan_output_fact`, `negative_margin_rows` из уже посчитанного `WritePayload`); новых полей БД нет ни одного |
| **II. Единый путь записи** | запись — только через сервис | Задача не добавляет ни одного пути записи: все пять изменяемых эндпоинтов — GET (кроме `/load`, который и раньше был единственным путём записи и им остаётся; меняется только состав ОТВЕТА, не запись) |
| **III. Write-safety** | транзакционность, идемпотентность, аудит, golden-master на `[Δ]` | Не применимо к чтению; единственная правка рядом с записью — `LoadResult.negative_margin_rows` добавляет поле в объект ОТВЕТА уже состоявшейся записи, не меняет ни сам INSERT, ни его условия. Golden-master `payload_to_jsonable` (F4) не затронут — он сериализует `WritePayload`, не `LoadResult` |
| **IV. Сверка с источником** | расхождение — отчёт, не тихий успех | Отчёт сверки не меняется по содержанию (AR-7) — только становится виднее уже существующее поле `measure_code` на экране (FR-016) |
| **V. Миграции** | схему меняет только alembic | Миграций в этой задаче нет; если бы понадобилась — это сигнал выхода за границы (Constraints спецификации), и работа была бы остановлена |
| **VI. Идентичность/защита** | новый эндпоинт защищён по умолчанию | Новых эндпоинтов нет вовсе; все пять существующих остаются под `RequiredUser` на роутере (AR-8) — расширение состава ответа не трогает `Depends` |
| **VII. Секреты** | нет секретов | Не затрагивается |

**Вывод**: нарушений нет; раздел Complexity Tracking не заполняется — единственное нетривиальное
архитектурное решение (дублирование алгоритма выбора колонок между Python и TypeScript,
research.md R4) обосновано отсутствием общего рантайма, а не обходом принципа, и не добавляет
абстракции сверх необходимого (наоборот, `research.md` R5 явно ОТКЛОНЯЕТ более тяжёлое решение —
новый тестовый фреймворк — в пользу встроенного инструмента).

## Project Structure

### Documentation (this feature)

```text
specs/012-interfeys-mery-vid-dogovora/
├── plan.md              # этот файл
├── spec.md              # требования (без §Clarifications — критических неоднозначностей не найдено)
├── research.md           # Phase 0: 10 решений (R1…R10) + правило «Вид договора всегда»
├── data-model.md          # Phase 1: формы ответов API + новые прикладные функции/типы
├── contracts/
│   ├── api-additions.md                    # аддитивные правила AR-1…AR-8 по пяти эндпоинтам
│   └── measure-column-selection-rule.md    # правило Р2/Р4 как контракт между Python/TS-реализациями
├── quickstart.md          # прогон проверок (включая новый `node --test`) + чек-лист приёмки
└── checklists/requirements.md
```

`specs/001-registr-plan-vypuska/contracts/register-contract.md` НЕ меняется — задача не трогает
контракт регистра (схему/измерения/ресурсы), только JSON-API поверх него.

### Source Code (repository root)

```text
src/app/planning/
├── queries.py       # + batch_indicators(), + select_measure_columns();
│                     #   plan_output_dictionaries() + measure/indicator_measure/contract_type;
│                     #   _batch_rows_statement/fetch_batch_rows/batch_row_to_jsonable + 3 меры
├── export.py         # build_batches_workbook(rows, measure_columns) — динамическая шапка,
│                     #   контракт_type колонка, number_format мер
└── writer.py          # LoadResult: + negative_margin_rows (аддитивно, дефолт 0)

src/app/routers/plan_output.py   # /batches — indicator_codes/names; /batches/export — состав
                                   #   колонок + имя файла по содержимому; /load — indicator,
                                   #   skipped_preamble, negative_margin_rows в ответе

web/src/
├── planColumns.ts             # НОВЫЙ: measureColumnsForIndicators(), formatMeasureValue()
├── planColumns.test.ts         # НОВЫЙ: node:test — подмена indicator_measure → другой набор колонок
├── api.ts                       # PlanDictionaries/+3 ключа; PlanRow/+3 меры (mass_g → nullable);
│                                 #   PlanLoadResult/+3 поля; BatchSummary/+2 поля;
│                                 #   RowDiscrepancy/+measure_code; loadPlanOutput/+indicator;
│                                 #   downloadPlanTemplate(planKind, indicator)
└── pages/
    ├── PlanLoadPage.tsx          # селектор показателя (дефолт «План выпуска»), передача в
    │                              #   loadPlanOutput/downloadPlanTemplate; сводка — показатель/
    │                              #   преамбула/отрицательная маржа; ReconcileReportView — колонка
    │                              #   «Мера» (measure_code, подпись из dictionaries.measure)
    └── PlansPage.tsx              # динамические колонки мер (measureColumnsForIndicators) вместо
                                    #   фиксированной «Масса, г»; колонка «Вид договора»; форматирование
                                    #   через formatMeasureValue

tests/
├── test_plan_output_dictionaries.py   # + measure/indicator_measure/contract_type в ответе
├── test_plan_output_batches.py         # + indicator_codes/names (в т.ч. версия с >1 показателем
│                                         #   — сконструирована вручную вставкой строк, не через API)
├── unit/test_planning_queries.py        # НОВЫЙ: select_measure_columns — подмена declared measures
└── unit/test_planning_writer.py          # + LoadResult.negative_margin_rows
```

**Structure Decision**: новых модулей на бэкенде НЕТ — все правки в трёх уже существующих файлах
пакета `app/planning` и одном роутере (та же схема, что F9.2/F7.1 уже применяли к этому пакету).
На фронтенде — ровно один новый файл `planColumns.ts` (+ его тест): по той же причине, что
`indicators.py` появился в F9.2 отдельным модулем — логика используется двумя местами
(`PlansPage.tsx` и, для форматирования, потенциально любым будущим экраном) и не является ни
API-клиентом (`api.ts`), ни компонентом страницы.

## Phase 0 — исследование

Вынесено в [research.md](research.md). Десять решений:

- **R1** — форма `indicator_measure` в ответе: список записей, не словарь;
- **R2** — порядок мер — по `measures.MEASURE_CODES`, не по алфавиту;
- **R3** — показатель(и) версии в `/batches` — список, не первое значение, не исключение;
- **R4** — правило состава столбцов — одна логика, две реализации (Python/TS), обе тестируются
  подменой данных, не имени показателя;
- **R5** — тест фронтенда без нового npm-пакета: встроенный `node --test` (Node 24, проверено);
- **R6** — имя файла выгрузки переиспользует `_INDICATOR_FILENAME_SLUGS`, включая для «Плана
  выпуска» (мелкое, осознанное изменение имени файла — не контракт);
- **R7** — формат чисел на экране — единое правило для всех четырёх мер, не только для денег;
- **R8** — числовой формат ячеек xlsx — `#,##0.00` для всех мер, включая существующую массу;
- **R9** — заголовки колонок мер — из `dict_plan_measure.name`, без нового текста в коде;
- **R10** — вид договора — код колонки отображается как есть (код = имя, как у `plan_kind`/
  `direction`).

## Phase 1 — дизайн

- [data-model.md](data-model.md) — целевые формы пяти ответов API, две новые функции
  (`batch_indicators`, `select_measure_columns`), новый TS-модуль (`planColumns.ts`), изменения
  TS-типов `api.ts`.
- [contracts/api-additions.md](contracts/api-additions.md) — правила AR-1…AR-8: что именно
  аддитивно, какая семантика у новых полей, что НЕ входит в версионируемый контракт регистра.
- [contracts/measure-column-selection-rule.md](contracts/measure-column-selection-rule.md) — правило
  Р2/Р4 как контракт между Python- и TypeScript-реализациями, с инвариантами INV-1…INV-4.
- [quickstart.md](quickstart.md) — прогон проверок (включая новую команду `node --test`) и
  чек-лист приёмки на боевом контуре из восьми пунктов task-spec.

### Границы, зафиксированные дизайном

- **Схему не трогаем.** Ни одной миграции; все новые поля ответов — вывод из уже существующих
  колонок и справочников.
- **Разбор Excel и запись не трогаем.** `parser.py`, `layouts.py`, `indicators.py` (F9.2),
  `writer.build_write_payload` — без изменений; единственная правка рядом с записью — аддитивное
  поле в `LoadResult`, не влияющее на то, что пишется в БД.
- **Правила сверки не трогаем.** `reconciliation.py` — без изменений; отчёт сверки меняется только
  на экране (видимость уже существующего поля).
- **Новых эндпоинтов и новых фильтров нет.** Пять существующих эндпоинтов расширяются аддитивно;
  фильтр по виду договора — вне объёма (task-spec, «Что точно не входит»).

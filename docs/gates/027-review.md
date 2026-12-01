# Вердикт гейта - окно `027` <Э2-2 «Сохранить»: запись версии плана из экрана>

## Часть 1 - формальные признаки

verdict: **PASS**
commit: `462fac9`
base: `7109738`
Предыдущий гейт: `2ba6b23` - **PASS** (verify; вердикт - `docs/gates/027-verify.md`)
gate: `/speckit-review` - выпуск-гейт (review), **перед** продуктом (MR открывает
оператор), свежим взглядом, без участия в разработке
run: `2026-12-01`, диапазон - инкремент `7109738..462fac9` (2 коммита, 25 файлов,
4546+/125−; заморозка - `4c62150`, в инкремент не входит, прочитана как вход)
Точка замера: `462fac9` - последний продуктовый коммит; после него только docs
(`2ba6b23` вердикт verify, `be9ab1d` шапка брифа) - проверено
`git diff --name-only 462fac9..HEAD`: 3 docs-файла, продуктовых нет;
незакоммиченных правок нет (untracked `out/` - локальные файлы оператора вне инкремента)
suite: `944 passed / 0 failed / 0 errors / 0 skipped` - команды
`.venv/Scripts/python -m pytest -q` (587.81 с; `11 deselected` - помечены slow,
прогон прочего); `.venv/Scripts/python -m ruff check src tests` - All checks
passed; `web/` `npm test` - 80 pass / 0 fail / 0 skipped; `web/` `npm run build` -
ок (tsc --noEmit + vite build, 54.84 с)

Числа совпали с заморозкой `4c62150` и verify `2ba6b23` вместе с разложением:
944 = 912 (окно 026) + 32 (22 `test_plan_versions.py` + 7
`test_migration_0016_plan_version.py` + 2 `test_plan_versions_golden.py` + 1
`test_planning_formulas_golden.py`; `test_planning_screen.py` 17→17;
`unit/test_planning_parser.py` без изменений); 80 = 72 + 8 (`saveflow.test.ts`
17→22, +5; `rollupParity.test.ts` +3; `exportExcel.test.ts` без изменений).
Время прогонов - нагрузка машины, не состав.

### Ограничения подтверждения

- Интеграционные тесты - in-memory SQLite, не MS SQL (правило «SQLite не
  воспроизводит MS SQL»): гонка двух «Сохранить» на реальном UNIQUE и коды ошибок
  2601/2627 не воспроизводятся; ветка IntegrityError уходит в
  rollback→`_resolve_existing`, где выигрыш сравнивается по содержимому. DDL под
  MS SQL проверен компиляцией (`mssql.dialect()`), живая миграция на копии БД -
  человек (runbooks).
- `11 deselected` - помечены slow (выгрузки), оставлены с 024/025/026; `skip` - 0.
- Смоук/ui-check (697/0, 41/0) этим гейтом не перезапускались - числа из verify;
  продукт после `462fac9` не менялся (docs-only), для review этого достаточно.
- Review - по дифу, принципам и ловушкам; трасса REQ→код→проверка несёт вердикт
  verify и повторно не трассировалась.

## must_fix

Нет

## deferred

Не блокирующие находки; решение - в `docs/backlog.md` при следующей декомпозиции
(гейт код не правит).

- **should_fix** `src/app/routers/plan_versions.py:154-158` - код HTTP для
  «Согласовать» (404 против 422) выбирается подстрокой `"не найдена" in message`
  в человекочитаемом тексте `DeclaredRejectedError`. Сегодня поведение верное
  (тест `test_approve_missing_version_404` фиксирует 404), но контракт API
  привязан к формулировке сообщения: переформулировка молча меняет 404↔422.
  Фикс: доменное исключение по образцу `DeclaredStaleBasisError` (например
  `PlanVersionNotFoundError`) и явное сопоставление в роутере, как уже сделано
  для обеих 409-веток.
- **nit** `src/app/planning/screen_version.py:571-602` - литералы видов фактов
  («ЗаяУтв»/«Остатки»/«ФактПлан»/«ФактБрак») повторены строками в ветках сборки
  операндов, тогда как канон видов вынесен в `vitrine.py`, чей докстринг прямо
  запрещает второй источник правды. Переименование кода в `FACT_SOURCE_CODES`
  разойдётся с ветками молча («ЗаяНеСогл» - уже случай тихого пропуска по
  решению; паритет-тесты поймают только на фикстурах). Фикс: поосевые константы
  в `vitrine.py` (например `ORDERS_FACT_SOURCES`/`GROUP_FACT_SOURCES`), ветки -
  по ним.
- **nit** `migrations/versions/0016_plan_version.py` - FK
  `plan_version_input.declared_batch_id` без индекса (при том, что
  `ix_plan_version_capture`/`ix_plan_version_identity` добавлены осознанно и
  `0015_capture_id_indexes` - прецедент индексов под purge-пути). Пути удаления
  `declared_input_batch` сегодня нет, таблица мелкая - вреда нет; индекс появится
  вместе с ретенцией declared-входов, если таковая возникнет.

## Правки после `PASS`

После verify PASS (`2ba6b23`) продуктовый код не менялся: `be9ab1d` - docs-only
(шапка брифа), вне продуктового инкремента. Этим гейтом правки не вносились
(гейт код не правит).

## Гейты по итогам самопроверки

| Гейт-трасса (критерии приёмки) | Итог | Что для подтверждения |
|---|---|---|
| Баги и логика write-пути: атомарность «всё или ничего», идемпотентность `client_ref`, гонка двух «Сохранить», свёртка = сервер от операндов | PASS | `screen_version.py` `publish_plan_version`: один `commit`, rollback на любом сбое (`except Exception`), батч+строки+версия+входы+снимок - одна транзакция; повтор - сравнение заголовка+набора входов+ключей фактов (Decimal; сериализация golden `payload_to_jsonable`); гонка - UNIQUE + `IntegrityError`→rollback→`_resolve_existing`, неустранимый IntegrityError - 422 без записи; числа фронта не принимаются - payload несёт ссылки и срез (месяцы/замки/`ost_assign`), итог считает `compute_rollup` (`formulas.py`, порт TS, паритет-тесты на общих фикстурах REQ-8) |
| Безопасность/секреты | PASS | Гард на роутере в `main.py` (П5), оба эндпоинта `RequiredUser`; `created_by`/`loaded_by` из токена, клиент задать не может (принцип III); pydantic `extra="forbid"` + лимиты (64/64/500/255; ≤100 входов, ≤24 месяцев) дублированы доменом; секретов в дифе нет; 401-ветка `api.ts` повторяет канон `postDeclaredLoad`; сообщения об ошибках не раскрывают внутренности |
| Ловушки SQLite↔MS SQL в миграции 0016 | PASS | Только CREATE TABLE/INDEX (нет `ADD COLUMN`/`ALTER`/`DROP CONSTRAINT` - «ADD COLUMN NOT NULL DEFAULT» и прочее не применимо); ревизия `0016_plan_version` - 17 симв. ≤ 32; CHECK-литералы константами модуля, тройная сверка с моделями тестом (грабля F8.3); `created_at` DATETIME2+`SYSDATETIME()` - канон 0013 (у моделей `server_default=func.now()` - тест-фоллбэк create_all, по канону); downgrade - guard ДО DDL (`RuntimeError`, канон 0011/0013), порядок drop - дети→родители; грабля 10635 не применима (UPDATE/ребилда индексов нет) |
| Переиспользование: свёртка/fresh-проверки не дублируют declared-inputs | PASS | fresh-проверки - публичные helpers `check_fresh_capture`/`check_fresh_load_batch` (writer.py: rename без смены поведения, 4 внутренних вызова обновлены; `load_capture`/`load_load_batch` - тоже); свёртка - `formulas.py`, общий модуль pytest/node на общих фикстурах; канон витрины вынесен в `vitrine.py`, `planning_screen` дедуплицирован (CHANNEL_TO_DIRECTION/FACT_SOURCE_CODES/GRAMS_*/INDICATOR/`_metal`/`_latest_annual_batch` удалены из роутера в пользу импорта); новое - только сборка операндов версии по набору батчей (семантика «версия фиксирует набор», дубликата `current_value` нет); свежесть declared-набора не проверяется - осознанно, версия пиннит набор |
| Принципы П1-П6 и конституция | PASS | П1 - таблиц пользователей/хешей нет, автор из токена; П2 - схема только alembic (0016), приложение миграции не накатывает; П3 - секретов нет; П4 - код в `src/`, тесты в `tests/`; П5 - гард на роутере, не по забывчивости; П6 - бриф/ФД v8/заморозка предшествуют коду; append-only версий (принцип III write-safety) - согласование флагом статуса, строки версии не переписываются, откат защищён guard'ом |
| Стиль | PASS | frozen-slots dataclass, константы пределов синхронны моделям тестом (`test_model_literals_match_migration` - включая длины против `screen_version`), докстринги со ссылками на ФД/REQ; ruff All checks passed; фронт - чистый модуль `saveflow.ts` без DOM/API (node:test), переиспользование `DeclaredConflictError` для 409 обеих записей - документированное решение verify (deferred → backlog) |

## Архив

### Гейт 1 (verify) - PASS

Ограничений для MR не оставил: must_fix #1 (шапка брифа) - docs-only, устранён
`be9ab1d` вне продуктового инкремента; deferred (смежные группы в write-пути;
`PlanVersionConflictError` ≠ переиспользование `DeclaredConflictError`) - в
`docs/backlog.md`, к MR не блокирует.

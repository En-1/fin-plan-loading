# Заморозка и передача — фича `015`

```text
ФАЗА: гейты, завершены (PASS оба)
SHA: b9d267e; диапазон инкремента — 16c2902..b9d267e
ТЕСТЫ: pytest -q -> 678 passed / 0 skipped (11 deselected — маркер slow, отдельная команда pytest -m slow, не гейтит MR)
СОСТАВ ЧИСЛА: было 661 база + 17 новых = 678 (16 из реализации + 1 регрессионный тест из фикса must-fix)
СОСТАВ КОММИТА: migrations/versions/0009_capture_hygiene.py (новый, PAGE-сжатие теперь ПОСЛЕДНИМ
  шагом upgrade() — фикс must-fix круга 1 review, см. ниже);
  src/db/models.py (CaptureBatch.__table_args__ — UNIQUE(capture_id, grain); CaptureRow — колонка
  grain, составной FK, CHECK); src/app/capture/writer.py (publish_capture и build_capture_payload
  пишут grain у новых строк); tests/test_capture_schema.py (4 новых теста на CHECK/составной FK,
  2 существующих теста переписаны под новую форму); tests/test_migration_0009_capture_hygiene.py
  (13 тестов — 12 из реализации + 1 регрессионный на порядок сжатия/UNIQUE); tests/fixtures_capture.py,
  tests/test_capture_purge_chunks.py, tests/test_capture_purge_volume.py (добавлен grain в прямые
  INSERT строк — иначе NOT NULL); tests/golden/capture_write_payload_{summary,detail,unknown}.json
  (добавлено поле grain в каждую строку); docs/gates/015-{verify,review}.md (по 2 круга каждый);
  docs/backlog.md (5 should_fix находок); specs/015-gigiena-shemy-zahvata/{research.md,tasks.md}
  (уточнение по ходу реализации).
СДЕЛАНО:
  - REQ-1: PAGE-сжатие обеих таблиц, ветвится по диалекту (mssql-only), обратимо. Постусловие на
    SQLite не воспроизводится — проверено компиляцией DDL под mssql.dialect(); фактическое
    состояние на бою — post-deploy приёмка (quickstart.md, SQL-запрос дан).
  - REQ-2: денормализация capture_row.grain, UNIQUE(capture_id, grain) на capture_batch, составной
    FK fk_capture_row_batch_grain (заменяет одноколоночный fk_capture_row_batch), однострочный
    CHECK WITH CHECK ck_capture_row_grain_matches_references.
  - REQ-3: бэкфилл порциями по ЛОКАЛЬНОМУ диапазону row_no (внутри capture_id), сверка rowcount
    (посчитано непосредственно перед шагом), RuntimeError при расхождении. Протестировано на
    версии 6500 строк (> CHUNK_ROWS=5000 — порционность реально сработала) и версии из 0 строк.
  - REQ-4: два отдельных негативных теста (summary с заполненной ссылкой; detail с пустой
    ссылкой), плюс тест на несовпадение grain с составным FK и тест штатного приёма обеих форм.
  - upgrade → downgrade → upgrade — автотест на непустых таблицах (7000 строк), число строк и
    состав прочих колонок сверены до/после.
  - Путь записи (writer.py) обновлён — без этого первая публикация после релиза нарушила бы
    NOT NULL; golden-master перестроен явной правкой (не автогенерацией).
НЕ СДЕЛАНО: ничего из мандата не осталось.
ОТЛОЖЕНО: 5 should_fix находок гейтов, перенесены в docs/backlog.md («F8.3 — доводка после PASS»):
  mssql-ветка миграции не исполнена автотестом; совпадение текста CHECK между миграцией и models.py
  не закреплено тестом; test_backfill_does_not_touch_other_columns сверяет не все колонки; бэкфилл не
  коммитится по частям (одна alembic-транзакция на upgrade()); регрессионный тест на порядок
  сжатия/UNIQUE хрупок к рефакторингу (проверяет текст, не AST). Правка любого из них в этом окне
  запрещена — обнулила бы уже вынесенный PASS.
ОТКРЫТО: сжатие data_compression на живом MS SQL не подтверждено автоматической проверкой (в
  принципе невозможно в этом контуре — SQLite не воспроизводит) — подтверждается планирующим
  контуром после деплоя read-only каналом (quickstart.md, три SQL-запроса), **особо** индекс
  uq_capture_batch_capture_id_grain (предмет must-fix круга 1 review — сжатие которого зависело от
  порядка шагов миграции). Вопрос о сжатии capture_purge_run/capture_purge_item остаётся эскалацией
  к планирующему чату (не решался и не должен решаться этим окном).
ДАЛЬШЕ: гейты пройдены (verify — PASS/PASS, круг 2 после аннулирования правкой; review — FAIL/PASS,
  круг 2 — рестарт после must-fix). MR открывает оператор — у агента нет токена. push src/ ждёт слова
  владельца (ещё не выполнен). После деплоя — приёмка планирующим чатом по quickstart.md, включая
  ОСОБО индекс uq_capture_batch_capture_id_grain (предмет must-fix круга 1 review).
ГРАБЛИ: N'...' T-SQL литерал в тексте CHECK не парсится SQLite (одно и то же условие обязано быть
  ОДНИМ текстом на обоих диалектах — implicit conversion ASCII-литерала в NVARCHAR на MS SQL и без
  N-префикса безопасен). Прямые INSERT в capture_row по всему тестовому набору (fixtures_capture,
  test_capture_purge_chunks/volume) не проходят через writer.py и не подставляют grain
  автоматически — их пришлось найти и поправить по всему репозиторию (grep по `CaptureRow(`/
  `insert(CaptureRow)`), а не только в новых тестах.
```

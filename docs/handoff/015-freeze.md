# Заморозка и передача — фича `015`

```text
ФАЗА: реализация, завершена
SHA: 3e3a2bd; диапазон инкремента — 16c2902..3e3a2bd
ТЕСТЫ: pytest -q -> 677 passed / 0 skipped (11 deselected — маркер slow, отдельная команда pytest -m slow, не гейтит MR)
СОСТАВ ЧИСЛА: было 661 база + 16 новых = 677
СОСТАВ КОММИТА: migrations/versions/0009_capture_hygiene.py (новый);
  src/db/models.py (CaptureBatch.__table_args__ — UNIQUE(capture_id, grain); CaptureRow — колонка
  grain, составной FK, CHECK); src/app/capture/writer.py (publish_capture и build_capture_payload
  пишут grain у новых строк); tests/test_capture_schema.py (4 новых теста на CHECK/составной FK,
  2 существующих теста переписаны под новую форму); tests/test_migration_0009_capture_hygiene.py
  (новый, 12 тестов); tests/fixtures_capture.py, tests/test_capture_purge_chunks.py,
  tests/test_capture_purge_volume.py (добавлен grain в прямые INSERT строк — иначе NOT NULL);
  tests/golden/capture_write_payload_{summary,detail,unknown}.json (добавлено поле grain в каждую
  строку); specs/015-gigiena-shemy-zahvata/{research.md,tasks.md} (уточнение по ходу реализации).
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
ОТЛОЖЕНО: ничего — мандат закрытый, найденного сверх состава не было.
ОТКРЫТО: сжатие data_compression на живом MS SQL не подтверждено автоматической проверкой (в
  принципе невозможно в этом контуре — SQLite не воспроизводит) — подтверждается планирующим
  контуром после деплоя read-only каналом (quickstart.md, три SQL-запроса). Вопрос о сжатии
  capture_purge_run/capture_purge_item остаётся эскалацией к планирующему чату (не решался и не
  должен решаться этим окном).
ДАЛЬШЕ: /speckit-verify → /speckit-review на диапазоне 16c2902..3e3a2bd; после PASS обоих — push
  src/ ждёт слова владельца (ещё не выполнен); после деплоя — приёмка планирующим чатом по
  quickstart.md.
ГРАБЛИ: N'...' T-SQL литерал в тексте CHECK не парсится SQLite (одно и то же условие обязано быть
  ОДНИМ текстом на обоих диалектах — implicit conversion ASCII-литерала в NVARCHAR на MS SQL и без
  N-префикса безопасен). Прямые INSERT в capture_row по всему тестовому набору (fixtures_capture,
  test_capture_purge_chunks/volume) не проходят через writer.py и не подставляют grain
  автоматически — их пришлось найти и поправить по всему репозиторию (grep по `CaptureRow(`/
  `insert(CaptureRow)`), а не только в новых тестах.
```

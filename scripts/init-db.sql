-- =============================================================================
-- fin-plan — инициализация внешнего MS SQL Server.
--
-- Исполняется ОДИН РАЗ под sysadmin перед первым деплоем.
-- Идемпотентный — повторный запуск ничего не ломает (пароли ротируются).
--
-- Что делает:
--   1. Создаёт SQL-логин fin_plan_app, под которым работает приложение.
--   2. Создаёт SQL-логин fin_plan_ro — только чтение (BI, аналитика, отладка).
--   3. Создаёт пользователей в app_fin_plan_db и выдаёт права:
--      fin_plan_app — db_owner (сам накатывает alembic-миграции при деплое);
--      fin_plan_ro  — db_datareader + db_denydatawriter (запись запрещена явно).
--
-- ВАЖНО — перед запуском:
--   - БД app_fin_plan_db должна существовать.
--   - Замените $(app_password) / $(ro_password) на сгенерированные длинные
--     пароли. Пароли положите в Vaultwarden и в GitLab CI/CD Variables
--     (Protected + Masked). Спецсимволы пароля в DATABASE_URL нужно
--     percent-encode (@ -> %40, $ -> %24), поэтому проще генерировать
--     URL-safe пароль из букв и цифр.
--
-- Запуск:
--   sqlcmd -S 10.0.3.74,1433 -U sa -P '<SA-ПАРОЛЬ>' -C \
--          -v app_password="<СТРОНГ-ПАРОЛЬ>" ro_password="<СТРОНГ-ПАРОЛЬ>" \
--          -i scripts/init-db.sql
-- =============================================================================

-- ---------------------------------------------------------------------------
-- 1. ЛОГИН ПРИЛОЖЕНИЯ
-- ---------------------------------------------------------------------------
IF NOT EXISTS (SELECT 1 FROM sys.server_principals WHERE name = N'fin_plan_app')
    CREATE LOGIN fin_plan_app
        WITH PASSWORD = N'$(app_password)',
             CHECK_POLICY = ON,
             CHECK_EXPIRATION = OFF,
             DEFAULT_DATABASE = app_fin_plan_db;
ELSE
    ALTER LOGIN fin_plan_app WITH PASSWORD = N'$(app_password)';
GO

-- ---------------------------------------------------------------------------
-- 2. ЛОГИН «ТОЛЬКО ЧТЕНИЕ»
-- ---------------------------------------------------------------------------
IF NOT EXISTS (SELECT 1 FROM sys.server_principals WHERE name = N'fin_plan_ro')
    CREATE LOGIN fin_plan_ro
        WITH PASSWORD = N'$(ro_password)',
             CHECK_POLICY = ON,
             CHECK_EXPIRATION = OFF,
             DEFAULT_DATABASE = app_fin_plan_db;
ELSE
    ALTER LOGIN fin_plan_ro WITH PASSWORD = N'$(ro_password)';
GO

-- ---------------------------------------------------------------------------
-- 3. ПОЛЬЗОВАТЕЛИ БД И ПРАВА
-- ---------------------------------------------------------------------------
USE app_fin_plan_db;
GO

IF NOT EXISTS (SELECT 1 FROM sys.database_principals WHERE name = N'fin_plan_app')
    CREATE USER fin_plan_app FOR LOGIN fin_plan_app;
GO

-- Приложение владеет схемой: создаёт/меняет таблицы при alembic upgrade head.
ALTER ROLE db_owner ADD MEMBER fin_plan_app;
GO

IF NOT EXISTS (SELECT 1 FROM sys.database_principals WHERE name = N'fin_plan_ro')
    CREATE USER fin_plan_ro FOR LOGIN fin_plan_ro;
GO

-- Чтение всех таблиц. db_denydatawriter — явный запрет записи: DENY побеждает
-- GRANT, поэтому даже ошибочная выдача db_datawriter не откроет запись.
ALTER ROLE db_datareader     ADD MEMBER fin_plan_ro;
ALTER ROLE db_denydatawriter ADD MEMBER fin_plan_ro;
GRANT VIEW DEFINITION TO fin_plan_ro;
GO

-- ---------------------------------------------------------------------------
-- 4. ФИНАЛЬНАЯ САМОПРОВЕРКА
-- ---------------------------------------------------------------------------
SELECT
    DB_NAME()                                                   AS db,
    USER_NAME(m.member_principal_id)                            AS db_user,
    USER_NAME(m.role_principal_id)                              AS role_name
FROM sys.database_role_members AS m
WHERE USER_NAME(m.member_principal_id) IN (N'fin_plan_app', N'fin_plan_ro')
ORDER BY db_user, role_name;
GO

-- Ожидаемый вывод:
--        db        |   db_user    |      role_name
-- -----------------+--------------+---------------------
--  app_fin_plan_db | fin_plan_app | db_owner
--  app_fin_plan_db | fin_plan_ro  | db_datareader
--  app_fin_plan_db | fin_plan_ro  | db_denydatawriter

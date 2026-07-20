"""fin-plan — конфиг (pydantic-settings)."""
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    # --- App ---
    app_host: str = "0.0.0.0"
    app_port: int = 8080
    app_env: str = Field("dev", description="dev / test / prod")
    log_level: str = "INFO"

    # --- БД app_fin_plan_db (внешний MS SQL Server) ---
    # Один URL на оба драйвера: alembic ходит по нему как есть (mssql+pyodbc),
    # приложение приводит его к async-эквиваленту (mssql+aioodbc) в db.session.
    database_url: str

    # --- retail_users identity (ADR-0001) ---
    # Сервис НЕ выпускает токены — только проверяет подпись retail_users.
    retail_users_base_url: str = ""        # HTTP-адрес для прокси-логина
    retail_users_jwks_url: str = ""        # предпочтительно: публичный ключ из JWKS
    retail_users_jwt_public_key: str = ""  # PEM-fallback, если JWKS не задан
    # ВНИМАНИЕ: код сервиса в retail_users — через ПОДЧЁРКИВАНИЕ (fin_plan),
    # в отличие от имени репозитория, образа и поддомена (fin-plan). Это значение
    # claim-а в токене, а не hostname, поэтому правило «хосты только через дефис»
    # здесь не действует. Ошибка в символе даёт 403 при исправном сервисе.
    retail_users_service_code: str = "fin_plan"


_settings: Settings | None = None


def get_settings() -> Settings:
    global _settings
    if _settings is None:
        _settings = Settings()
    return _settings


def reset_settings_cache() -> None:
    """Для тестов — сбросить синглтон Settings, чтобы перечитать env."""
    global _settings
    _settings = None

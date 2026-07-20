"""Приведение DATABASE_URL к async-драйверу (один URL на alembic и приложение)."""
from __future__ import annotations

from db.session import _coerce_async_url

_QUERY = "driver=ODBC+Driver+18+for+SQL+Server&TrustServerCertificate=yes"


def test_pyodbc_url_becomes_aioodbc():
    out = _coerce_async_url(
        f"mssql+pyodbc://fin_plan_app:pw@10.0.3.74:1433/app_fin_plan_db?{_QUERY}"
    )
    assert out == f"mssql+aioodbc://fin_plan_app:pw@10.0.3.74:1433/app_fin_plan_db?{_QUERY}"


def test_bare_mssql_url_becomes_aioodbc():
    assert _coerce_async_url("mssql://u:p@host/db") == "mssql+aioodbc://u:p@host/db"


def test_already_async_url_is_unchanged():
    url = f"mssql+aioodbc://u:p@host:1433/db?{_QUERY}"
    assert _coerce_async_url(url) == url


def test_sqlite_url_becomes_aiosqlite():
    assert _coerce_async_url("sqlite:///:memory:") == "sqlite+aiosqlite:///:memory:"

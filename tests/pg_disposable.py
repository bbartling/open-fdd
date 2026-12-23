"""A throwaway database on the disposable PostgreSQL server used by the parity lane (POSTGRES_TEST_URL)."""
from __future__ import annotations

import os
import secrets
from contextlib import contextmanager
from urllib.parse import urlparse, urlunparse

import pytest


def configured() -> bool:
    return bool(os.environ.get("POSTGRES_TEST_URL")) and os.environ.get("OPENFDD_PG_TEST_DISPOSABLE") == "1"


@contextmanager
def database():
    """Yield an autocommit psycopg connection to a new database, dropped afterwards."""
    if not configured():
        pytest.skip("needs POSTGRES_TEST_URL and OPENFDD_PG_TEST_DISPOSABLE=1")
    import psycopg

    base = os.environ["POSTGRES_TEST_URL"]
    name = f"openfdd_test_{secrets.token_hex(6)}"
    with psycopg.connect(base, autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{name}"')
        try:
            with psycopg.connect(urlunparse(urlparse(base)._replace(path=f"/{name}")), autocommit=True) as con:
                con.execute("SET TIME ZONE 'UTC'")
                yield con
        finally:
            admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')

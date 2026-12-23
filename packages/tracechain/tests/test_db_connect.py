"""S01-3: a db test reaches the PostgreSQL named by TRACECHAIN_TEST_DSN with psycopg."""

import psycopg
import pytest

pytestmark = pytest.mark.db


def test_select_one(pg_conn: psycopg.Connection[tuple[object, ...]]) -> None:
    with pg_conn.cursor() as cursor:
        cursor.execute("SELECT 1")
        assert cursor.fetchone() == (1,)

"""The few driver differences between DuckDB and PostgreSQL (psycopg) for the ``fdd.rdf_*`` relations."""
from __future__ import annotations

from contextlib import contextmanager
from typing import Any, Iterable, Iterator, Mapping, Sequence


def is_postgres(con: Any) -> bool:
    return type(con).__module__.split(".")[0] in {"psycopg", "psycopg2"}


def execute(con: Any, sql: str, params: Sequence[Any] = ()):
    """Run ``sql`` written with ``?`` placeholders on either driver. Do not put a literal ``?`` or ``%`` in ``sql``."""
    if is_postgres(con):
        return con.execute(sql.replace("?", "%s"), list(params))
    return con.execute(sql, list(params))


def table_columns(con: Any, table: str) -> set[str]:
    schema, name = table.split(".")
    rows = execute(
        con,
        "SELECT column_name FROM information_schema.columns WHERE table_schema = ? AND table_name = ?",
        [schema, name],
    ).fetchall()
    return {str(row[0]) for row in rows}


def insert_rows(con: Any, table: str, rows: Iterable[Mapping[str, Any]]) -> None:
    rows = list(rows)
    if not rows:
        return
    cols = list(rows[0])
    postgres = is_postgres(con)
    marks = ", ".join("%s" if postgres else "?" for _ in cols)
    (con.cursor() if postgres else con).executemany(
        f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({marks})", [[row[c] for c in cols] for row in rows]
    )


@contextmanager
def transaction(con: Any, *, lock_key: str | None = None) -> Iterator[None]:
    """All or nothing. On PostgreSQL this joins a transaction the caller already opened (the caller then commits),
    and ``lock_key`` makes concurrent writers of the same key wait for each other."""
    if is_postgres(con):
        with con.transaction():
            if lock_key is not None:
                execute(con, "SELECT pg_advisory_xact_lock(hashtextextended(?, 0))", [lock_key])
            yield
        return
    con.execute("BEGIN TRANSACTION")
    try:
        yield
        con.execute("COMMIT")
    except BaseException:
        con.execute("ROLLBACK")
        raise

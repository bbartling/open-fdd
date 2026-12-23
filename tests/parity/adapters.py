"""In-repo engine adapters (implement open_fdd.parity.EngineAdapter).

``DuckDBAdapter`` runs the rendered PostgreSQL pack in DuckDB (UTC). It installs ``duckdb_helpers_sql``
from ``pack-postgres.json`` (the macros in ``sql/fdd/duckdb/duckdb_helpers.sql``).

``PostgresAdapter`` runs the same pack and canonical ``sql/fdd/postgres/postgres_helpers.sql`` on a standalone plain
PostgreSQL server without Timescale (``POSTGRES_TEST_URL`` + ``OPENFDD_PG_TEST_DISPOSABLE=1``; creates and drops its own
disposable database).

``TimescaleAdapter`` runs the same pack on a real TimescaleDB, from raw samples to stored results, through the core tables
(fdd.point, fdd.input_sample, fdd.rule_result). It needs ``PGURL`` + ``OPENFDD_TS_TEST_DISPOSABLE=1`` and also creates and
drops its own database. ``ingest="si"`` (default) stores the SI fixture; ``ingest="native"`` stores imperial samples and lets
``fdd.input_sample`` convert them.
"""
from __future__ import annotations

import copy
import json
import math
import os
import secrets
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence
from urllib.parse import urlparse, urlunparse

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
PACK_PG_PATH = ROOT / "sql" / "fdd" / "generated" / "pack-postgres.json"
CORE_SCHEMA_PATH = ROOT / "sql" / "fdd" / "schema" / "core.sql"
PG_HELPERS_PATH = ROOT / "sql" / "fdd" / "postgres" / "postgres_helpers.sql"
DUCKDB_HELPERS_PATH = ROOT / "sql" / "fdd" / "duckdb" / "duckdb_helpers.sql"
# The macros the DuckDB parity tests execute. The pack copies this file; DuckDBAdapter installs the pack copy.
DUCKDB_HELPERS_SQL = DUCKDB_HELPERS_PATH.read_text(encoding="utf-8")

from open_fdd.parity.duckdb_adapter import (  # noqa: E402,F401  (moved to the package, #1958)
    DuckDBAdapter as _PkgDuckDBAdapter, _cell_value, _peak_rss_mb, _sanitize_rows, _sanitize_value, _table_columns)
from open_fdd.parity.history_dedup import (  # noqa: E402
    apply_history_dedup_sql,
    dedup_select_sql,
    dedup_sensor_select_sql,
    parity_prepared_history,
)
from open_fdd.parity import to_imperial  # noqa: E402
from open_fdd.parity.imperial import CONVERSIONS  # noqa: E402
from open_fdd.parity.zone_fraction import apply_zone_satisfied_fraction_to_history  # noqa: E402


class DuckDBAdapter(_PkgDuckDBAdapter):
    """The package adapter, pointed at the source pack so the repo tests never run a stale packaged copy."""

    def __init__(self, parquet: bool = False):
        super().__init__(parquet, pack_path=PACK_PG_PATH)


def postgres_configured() -> bool:
    """True when a standalone disposable PostgreSQL server is configured (distinct from Timescale's PGURL)."""
    return bool(os.environ.get("POSTGRES_TEST_URL")) and os.environ.get("OPENFDD_PG_TEST_DISPOSABLE") == "1"


def datafusion_configured() -> bool:
    """True when the optional DataFusion parity leg is installed (#1835 slice E)."""
    try:
        import datafusion  # noqa: F401
        import pyarrow  # noqa: F401
    except ImportError:
        return False
    return True


def _url_for_db(base_url: str, dbname: str) -> str:
    parsed = urlparse(base_url)
    return urlunparse(parsed._replace(path=f"/{dbname}"))


@contextmanager
def disposable_database(base_url: str, name: str):
    """A connection to a new database on ``base_url``'s server. The database is dropped afterwards."""
    import psycopg

    dbname = f"openfdd_{name}_{secrets.token_hex(6)}"
    with psycopg.connect(base_url, autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{dbname}"')
    try:
        with psycopg.connect(_url_for_db(base_url, dbname), autocommit=True) as conn:
            conn.execute("SET TIME ZONE 'UTC'")
            yield conn
    finally:
        with psycopg.connect(base_url, autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{dbname}" WITH (FORCE)')


class PostgresAdapter:
    """Runs the rendered PostgreSQL rule pack and ``postgres_helpers.sql`` on standalone PostgreSQL (no Timescale)."""

    name = "postgres"
    url_variable = "POSTGRES_TEST_URL"

    def __init__(self):
        self._dataset = None
        self._pack: dict | None = None
        self.stats: dict = {}
        self.raw: dict = {}

    @staticmethod
    def configured() -> bool:
        return postgres_configured()

    def load(self, dataset) -> None:
        if not self.configured():
            raise RuntimeError(f"{type(self).__name__} needs {self.url_variable} and its disposable opt-in variable")
        self._dataset = dataset
        self._pack = json.loads(PACK_PG_PATH.read_text(encoding="utf-8"))

    def run(self, rule_ids: Sequence[str] | None = None, rule_sql: dict | None = None) -> dict[str, list[dict]]:
        if self._dataset is None or self._pack is None:
            raise RuntimeError("load(dataset) before run()")
        t0 = time.time()
        with disposable_database(os.environ[self.url_variable], f"{self.name}_parity") as conn:
            conn.execute(PG_HELPERS_PATH.read_text(encoding="utf-8"))
            self._load_inputs(conn)
            t1 = time.time()
            results, errors, rule_ms = self._run_rules(conn, list(rule_ids or self._pack["rules"]), rule_sql or {})
            timing = {f"{self.name}_load_ms": int((t1 - t0) * 1000), f"{self.name}_rules_ms": int((time.time() - t1) * 1000)}
            results = self._finish(conn, results)
        memory = {f"{self.name}_rss_peak_mb": _peak_rss_mb()}
        self.raw.update(results={self.name: results}, errors=errors, timing=timing, memory=memory)
        self.stats = {"wall_s": round(time.time() - t0, 3), "timing": timing, "memory": memory, "errors": errors, "rule_ms": rule_ms}
        return results

    def _load_inputs(self, conn) -> None:
        cols = _table_columns(self._pack, self._dataset)
        history = parity_prepared_history(self._dataset.history)
        self._create_inputs(conn, cols)
        self._insert(conn, "history", cols, history)
        self._insert(conn, "sensor_history", cols, self._dataset.sensor_history)
        self._insert_site_inputs(conn, cols)
        for table, select in (("history", dedup_select_sql), ("sensor_history", dedup_sensor_select_sql)):
            for stmt in apply_history_dedup_sql(table, select(cols[table])):
                conn.execute(stmt)
        self._index_history(conn)

    @staticmethod
    def _create_inputs(conn, cols: dict) -> None:
        pg_type = {"double": "DOUBLE PRECISION", "text": "VARCHAR", "timestamp": "TIMESTAMPTZ"}
        for table, spec in cols.items():
            ddl = ", ".join(f'"{c["name"]}" {pg_type[c["type"]]}' for c in spec)
            conn.execute(f"CREATE TABLE {table} ({ddl})")

    @staticmethod
    def _insert(conn, table: str, cols: dict, rows: Sequence[dict]) -> None:
        names = ", ".join(f'"{c["name"]}"' for c in cols[table])
        with conn.cursor() as cur, cur.copy(f"COPY {table} ({names}) FROM STDIN") as copy:
            for row in rows:
                copy.write_row([_cell_value(row, c) for c in cols[table]])

    def _insert_site_inputs(self, conn, cols: dict) -> None:
        """The inputs that do not come from equipment points."""
        for table in ("weather", "sweep_series", "utility_interval", "utility_monthly", "input_point"):
            if table in cols:
                self._insert(conn, table, cols, getattr(self._dataset, table, None) or [])

    @staticmethod
    def _index_history(conn) -> None:
        conn.execute("CREATE INDEX IF NOT EXISTS history_eq_ts ON history(equipment_id, timestamp_utc)")
        conn.execute("ANALYZE history")

    def _run_rules(self, conn, rule_ids: list[str], rule_sql: dict):
        results: dict[str, list[dict]] = {}
        errors: dict[str, str] = {}
        rule_ms: dict[str, float] = {}
        for rid in rule_ids:
            started = time.perf_counter()
            try:
                with conn.cursor() as cur:
                    cur.execute(rule_sql.get(rid) or self._pack["rules"][rid]["sql"])
                    results[rid] = _sanitize_rows([d[0] for d in cur.description], cur.fetchall())
            except Exception as exc:
                errors[f"{self.name} {rid}"] = str(exc)
                results[rid] = []
            rule_ms[rid] = round((time.perf_counter() - started) * 1000, 2)
        return results, errors, rule_ms

    def _finish(self, conn, results: dict) -> dict:
        return results

    def close(self) -> None:
        self._dataset = None


def timescale_configured() -> bool:
    """True when a disposable TimescaleDB is configured for the tests (never inferred from anything else)."""
    return bool(os.environ.get("PGURL")) and os.environ.get("OPENFDD_TS_TEST_DISPOSABLE") == "1"


def native_scale(unit: str | None) -> tuple[float, float]:
    """``(si_scale, si_offset)`` for a stored unit: value_si = value * si_scale + si_offset."""
    for imperial_unit, _, to_si in CONVERSIONS.values():
        if unit == imperial_unit:
            return to_si(1.0) - to_si(0.0), to_si(0.0)
    return 1.0, 0.0


class TimescaleAdapter(PostgresAdapter):
    """Raw samples in a hypertable -> fdd.point / fdd.input_sample -> rules -> fdd.rule_result, and back out of it."""

    name = "timescale"
    url_variable = "PGURL"
    site = "parity"

    def __init__(self, ingest: str = "si"):
        if ingest not in ("si", "native"):
            raise ValueError(ingest)
        super().__init__()
        self.ingest = ingest

    @staticmethod
    def configured() -> bool:
        return timescale_configured()

    def _load_inputs(self, conn) -> None:
        dataset = self._dataset
        points, samples = (to_imperial(dataset) if self.ingest == "native" else dataset).to_core_rows(self.site)
        self._create_store(conn, points, samples)
        cols = _table_columns(self._pack, dataset)
        self._create_inputs(conn, cols)
        types = {c["name"]: c["type"] for c in cols["history"]}
        roles = sorted({p["role"] for p in points if not p.get("series") and p["role"] in types})
        pivots = ", ".join(
            f"MAX(s.value) FILTER (WHERE p.role = '{role}'){'::text' if types[role] == 'text' else ''}" for role in roles
        )
        conn.execute(f"""
            INSERT INTO history (equipment_id, timestamp_utc, {", ".join(roles)})
            SELECT p.equipment_id, s.ts, {pivots}
            FROM fdd.input_sample s JOIN fdd.point p USING (site_id, point_key)
            WHERE NOT p.attrs ? 'series' GROUP BY 1, 2""")
        conn.execute("""
            INSERT INTO sensor_history (equipment_id, series_id, sensor_role, unit, timestamp_utc, value)
            SELECT p.equipment_id, p.point_key, p.role, p.unit, s.ts, s.value
            FROM fdd.input_sample s JOIN fdd.point p USING (site_id, point_key) WHERE p.attrs ? 'series'""")
        self._insert_site_inputs(conn, cols)
        # the one history role a loader derives itself instead of reading a point
        fraction = [
            (r["zone_satisfied_fraction"], r["equipment_id"], r["ts"] / 1000)
            for r in apply_zone_satisfied_fraction_to_history(dataset.history)
            if r.get("zone_satisfied_fraction") is not None
        ]
        self._index_history(conn)
        with conn.cursor() as cur:
            cur.executemany(
                "UPDATE history SET zone_satisfied_fraction = %s WHERE equipment_id = %s AND timestamp_utc = to_timestamp(%s)",
                fraction,
            )
        self.raw = {"ingest": self.ingest, "input_sample_columns": self._input_sample_columns(conn)}
        self.raw["index_plan"] = self._sample_plan(conn, points[0]["point_key"])
        self._compare_history(conn, roles)

    def _create_store(self, conn, points: list[dict], samples: list[tuple]) -> None:
        """What a host brings: its own sample table, one fdd.point row per point, and the fdd.input_sample view."""
        conn.execute("CREATE EXTENSION IF NOT EXISTS timescaledb")
        conn.execute(CORE_SCHEMA_PATH.read_text(encoding="utf-8"))
        conn.execute("CREATE TABLE public.sample (site_id text, point_key text, ts timestamptz NOT NULL, value double precision)")
        conn.execute("SELECT create_hypertable('public.sample', 'ts', chunk_time_interval => interval '1 day')")
        conn.execute("SELECT create_hypertable('fdd.rule_result', 'window_end')")
        conn.execute("CREATE INDEX ON public.sample (site_id, point_key, ts DESC)")
        conn.execute("""
            CREATE VIEW fdd.input_sample AS
            SELECT p.site_id, p.point_key, s.ts, s.value * p.si_scale + p.si_offset AS value
            FROM fdd.point p JOIN public.sample s USING (site_id, point_key)""")
        with conn.cursor() as cur:
            cur.executemany(
                """INSERT INTO fdd.point (site_id, point_key, equipment_id, role, kind, unit, source_unit, si_scale, si_offset, attrs)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)""",
                [(p["site_id"], p["point_key"], p["equipment_id"], p["role"], p["kind"], p["si_unit"], p["unit"],
                  *native_scale(p["unit"]), '{"series": true}' if p.get("series") else "{}") for p in points],
            )
            with cur.copy("COPY public.sample (site_id, point_key, ts, value) FROM STDIN") as copy:
                for site, key, ts, value in samples:
                    copy.write_row([site, key, datetime.fromtimestamp(ts / 1000, tz=timezone.utc), value])
        conn.execute("ANALYZE public.sample")

    @staticmethod
    def _input_sample_columns(conn) -> dict[str, str]:
        return dict(conn.execute(
            """SELECT attname, format_type(atttypid, atttypmod) FROM pg_attribute
               WHERE attrelid = 'fdd.input_sample'::regclass AND attnum > 0""").fetchall())

    def _sample_plan(self, conn, point_key: str) -> list[str]:
        """The scans of one point's read, with sequential scans discouraged: is the (point, time) index usable at all?"""
        conn.execute("SET enable_seqscan = off")
        plan = conn.execute(
            f"EXPLAIN SELECT avg(value) FROM fdd.input_sample WHERE site_id = '{self.site}' AND point_key = '{point_key}'"
        ).fetchall()
        conn.execute("RESET enable_seqscan")
        return [line for (line,) in plan if " on _hyper_" in line]

    def _compare_history(self, conn, roles: list[str]) -> None:
        """Every loaded SI cell against the dataset (1e-9 relative)."""
        want = {(r["equipment_id"], r["ts"]): r for r in self._dataset.history}
        with conn.cursor() as cur:
            cur.execute(f"SELECT equipment_id, (EXTRACT(EPOCH FROM timestamp_utc) * 1000)::bigint, {', '.join(roles)} FROM history")
            got = {(row[0], row[1]): dict(zip(roles, row[2:])) for row in cur}
        bad = [f"unexpected row {key}" for key in got.keys() - want.keys()]
        for key, row in want.items():
            for role in roles:
                expected, value = _number(row.get(role)), _number(got.get(key, {}).get(role))
                if (expected is None) != (value is None) or (
                    expected is not None and not math.isclose(expected, value, rel_tol=1e-9, abs_tol=1e-9)
                ):
                    bad.append(f"{key} {role}: {value} != {expected}")
        self.raw["history_mismatches"] = bad
        self._loaded_history = got

    def loaded_dataset(self, dataset):
        """``dataset`` with the values the store returned, for a like-for-like run on another engine."""
        out = copy.deepcopy(dataset)
        out.__dict__.pop("sensor_history", None)
        for row in out.history:
            row.update({k: _number(v) for k, v in self._loaded_history.get((row["equipment_id"], row["ts"]), {}).items()})
        return out

    def _finish(self, conn, results: dict) -> dict:
        """Store the rows in fdd.rule_result, twice, and answer what is read back."""
        start, end = (datetime.fromtimestamp(ms / 1000, tz=timezone.utc) for ms in self._dataset.history_window_ms())
        stored = []
        for rule_id, rows in results.items():
            for row in rows:
                hours = row.get("fault_hours")
                status = "METRIC" if "fault_hours" not in row else "INCONCLUSIVE" if hours is None else "FAULT" if hours > 0 else "PASS"
                stored.append((
                    self.site, row.get("equipment_id") or "", rule_id, row.get("series_id") or "", start, end, status, hours,
                    row.get("covered_hours"), row.get("fault_pct"), row.get("sensor_role"), self.name,
                    json.dumps({"outputs": row}, default=float),
                ))
        counts = []
        for _ in range(2):
            with conn.cursor() as cur:
                cur.executemany(
                    """INSERT INTO fdd.rule_result (site_id, equipment_id, rule_id, subject_key, window_start, window_end, status,
                         fault_hours, covered_hours, fault_pct, role, engine, diagnostics)
                       VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)
                       ON CONFLICT (site_id, equipment_id, rule_id, subject_key, window_start, window_end, rule_hash, config_hash)
                       DO UPDATE SET fault_hours = EXCLUDED.fault_hours, diagnostics = EXCLUDED.diagnostics""",
                    stored,
                )
            counts.append(conn.execute("SELECT count(*) FROM fdd.rule_result").fetchone()[0])
        self.raw["stored"] = {"rows": len(stored), "first_write": counts[0], "second_write": counts[1]}
        back: dict[str, list[dict]] = {rule_id: [] for rule_id in results}
        for rule_id, hours, covered, pct, outputs in conn.execute(
            """SELECT rule_id, fault_hours, covered_hours, fault_pct, diagnostics -> 'outputs' FROM fdd.rule_result
               ORDER BY rule_id, equipment_id, subject_key"""):
            typed = {"fault_hours": hours, "covered_hours": covered, "fault_pct": pct}
            back[rule_id].append({k: typed.get(k, v) for k, v in outputs.items()})
        return back


def _number(value: Any) -> float | None:
    """A history cell as the numeric fdd.input_sample stores it (the text role holds 'Occupied' or a number)."""
    if value is None:
        return None
    try:
        return float(value)
    except ValueError:
        return 1.0 if value.strip().lower() == "occupied" else 0.0


ADAPTERS = {
    "duckdb": lambda: DuckDBAdapter(),
    "duckdb-parquet": lambda: DuckDBAdapter(parquet=True),
    "postgres": lambda: PostgresAdapter(),
    "timescale": lambda: TimescaleAdapter(ingest="si"),
}
if datafusion_configured():

    def _datafusion_adapter():
        from open_fdd.parity.datafusion_adapter import DataFusionAdapter

        return DataFusionAdapter(pack_path=PACK_PG_PATH)

    ADAPTERS["datafusion"] = _datafusion_adapter

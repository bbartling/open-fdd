"""In-repo engine adapters (implement open_fdd.parity.EngineAdapter).

``NodeEngineAdapter("duckdb")`` runs the SQL pack through ``sql_run.mjs`` (Node ``@duckdb/node-api``, no WASM) on a
Python-generated dataset.

``DuckDBAdapter`` runs the rendered PostgreSQL pack in DuckDB (UTC). It installs ``duckdb_helpers_sql``
from ``pack-postgres.json`` (the macros in ``sql/fdd/duckdb/duckdb_helpers.sql``), the same text the native
DuckDB engine installs. ``NodeEngineAdapter("duckdb")`` runs that engine through ``sql_run.mjs``.

``PostgresAdapter`` runs the same pack and canonical ``sql/fdd/postgres/postgres_helpers.sql`` on a standalone plain
PostgreSQL server without Timescale (``POSTGRES_TEST_URL`` + ``OPENFDD_PG_TEST_DISPOSABLE=1``; creates and drops its own
disposable database).

``TimescaleAdapter`` runs the same pack on a real TimescaleDB through the core tables (fdd.point, fdd.input_sample,
fdd.rule_result): it needs a server (``PGURL`` = admin connection, ``OPENFDD_TS_TEST_DISPOSABLE=1``; the runner creates
and drops its own database) and is skipped by the tests when none is configured. ``ingest="si"`` (default) loads the
exact same SI fixture as the other engines; ``ingest="native"`` exercises native-unit ingestion conversion.
"""
from __future__ import annotations

import copy
import json
import math
import os
import secrets
import shutil
import subprocess
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence
from urllib.parse import urlparse, urlunparse

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
PACK_PG_PATH = ROOT / "sql" / "fdd" / "generated" / "pack-postgres.json"
PG_HELPERS_PATH = ROOT / "sql" / "fdd" / "postgres" / "postgres_helpers.sql"
DUCKDB_HELPERS_PATH = ROOT / "sql" / "fdd" / "duckdb" / "duckdb_helpers.sql"
# The macros the DuckDB parity tests execute. The pack copies this file; DuckDBAdapter installs the pack copy.
DUCKDB_HELPERS_SQL = DUCKDB_HELPERS_PATH.read_text(encoding="utf-8")


def node() -> str:
    exe = shutil.which("node")
    if not exe:
        raise RuntimeError("node is required for the SQL side (nf-app engines)")
    return exe


from open_fdd.parity.duckdb_adapter import (  # noqa: E402,F401  (moved to the package, #1958)
    DuckDBAdapter as _PkgDuckDBAdapter, _cell_value, _peak_rss_mb, _sanitize_rows, _sanitize_value, _table_columns)
from open_fdd.parity.history_dedup import (  # noqa: E402
    apply_history_dedup_sql,
    dedup_select_sql,
    dedup_sensor_select_sql,
    parity_prepared_history,
)
from open_fdd.parity.zone_fraction import apply_zone_satisfied_fraction_to_history, parity_step_seconds  # noqa: E402


class DuckDBAdapter(_PkgDuckDBAdapter):
    """The package adapter, pointed at the source pack so the repo tests never run a stale packaged copy."""

    def __init__(self, parquet: bool = False):
        super().__init__(parquet, pack_path=PACK_PG_PATH)


class NodeEngineAdapter:
    """load(dataset) writes the loader JSON; run(rule_ids) spawns ``sql_run.mjs`` for this engine only."""

    def __init__(self, kind: str):
        if kind != "duckdb":
            raise ValueError(kind)
        self.kind = kind
        self.name = kind
        self._dir: Path | None = None
        self._ds_file: Path | None = None
        self.stats: dict = {}
        self.raw: dict = {}

    def load(self, dataset) -> None:
        self.close()
        self._dir = Path(tempfile.mkdtemp(prefix=f"parity_{self.kind}_"))
        self._ds_file = self._dir / "dataset.json"
        payload = dataset.to_loader_json()
        payload["history"] = apply_zone_satisfied_fraction_to_history(payload["history"])
        self._ds_file.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    def run(self, rule_ids: Sequence[str] | None = None, rule_sql: dict | None = None) -> dict[str, list[dict]]:
        if self._ds_file is None:
            raise RuntimeError("load(dataset) before run()")
        out = self._dir / "out.json"
        cmd = [node(), str(HERE / "sql_run.mjs"), "--dataset", str(self._ds_file), "--out", str(out), "--engines", self.kind]
        if rule_ids:
            cmd += ["--rules", ",".join(rule_ids)]
        if rule_sql:
            f = self._dir / "rule_sql.json"
            f.write_text(json.dumps(rule_sql), encoding="utf-8")
            cmd += ["--rule-sql", str(f)]
        t0 = time.time()
        proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
        if proc.returncode != 0:
            raise RuntimeError(f"sql_run.mjs failed:\n{proc.stdout}\n{proc.stderr}")
        self.raw = json.loads(out.read_text(encoding="utf-8"))
        self.stats = {"wall_s": time.time() - t0, "timing": self.raw["timing"], "memory": self.raw["memory"],
                      "errors": self.raw["errors"]}
        return self.raw["results"][self.kind]

    def close(self) -> None:
        if self._dir is not None:
            shutil.rmtree(self._dir, ignore_errors=True)
            self._dir = self._ds_file = None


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


class PostgresAdapter:
    """Runs the rendered PostgreSQL rule pack and ``postgres_helpers.sql`` on standalone PostgreSQL (no Timescale)."""

    name = "postgres"

    def __init__(self):
        self._dataset = None
        self._pack: dict | None = None
        self._prepared_history: list[dict] | None = None
        self.stats: dict = {}
        self.raw: dict = {}

    def load(self, dataset) -> None:
        if not postgres_configured():
            raise RuntimeError("PostgresAdapter needs POSTGRES_TEST_URL and OPENFDD_PG_TEST_DISPOSABLE=1")
        self._dataset = dataset
        self._pack = json.loads(PACK_PG_PATH.read_text(encoding="utf-8"))
        self._prepared_history = parity_prepared_history(dataset.history)

    def run(self, rule_ids: Sequence[str] | None = None, rule_sql: dict | None = None) -> dict[str, list[dict]]:
        if self._dataset is None or self._pack is None or self._prepared_history is None:
            raise RuntimeError("load(dataset) before run()")
        import psycopg

        base_url = os.environ["POSTGRES_TEST_URL"]
        token = secrets.token_hex(6)
        dbname = f"openfdd_pg_parity_{token}"
        target_ids = list(rule_ids) if rule_ids else list(self._pack["rules"].keys())

        results: dict[str, list[dict]] = {}
        errors: dict[str, str] = {}
        timing: dict[str, int] = {}
        rule_ms: dict[str, float] = {}
        t_wall = time.time()

        with psycopg.connect(base_url, autocommit=True) as admin:
            admin.execute(f'CREATE DATABASE "{dbname}"')
        try:
            with psycopg.connect(_url_for_db(base_url, dbname), autocommit=True) as conn:
                conn.execute("SET TIME ZONE 'UTC'")
                conn.execute(
                    "CREATE TABLE _openfdd_disposable (token text PRIMARY KEY, created_at timestamptz DEFAULT now())"
                )
                conn.execute("INSERT INTO _openfdd_disposable (token) VALUES (%s)", (token,))
                conn.execute(PG_HELPERS_PATH.read_text(encoding="utf-8"))

                t0 = time.time()
                cols = _table_columns(self._pack, self._dataset)
                input_map = {
                    "history": self._prepared_history,
                    "weather": self._dataset.weather,
                    "sensor_history": self._dataset.sensor_history,
                    "sweep_series": getattr(self._dataset, "sweep_series", []),
                    "utility_interval": self._dataset.utility_interval,
                    "utility_monthly": self._dataset.utility_monthly,
                    "input_point": getattr(self._dataset, "input_point", None) or [],
                }
                pg_type = {"double": "DOUBLE PRECISION", "text": "VARCHAR", "timestamp": "TIMESTAMPTZ"}
                for table, spec in cols.items():
                    ddl = ", ".join(f'"{c["name"]}" {pg_type[c["type"]]}' for c in spec)
                    conn.execute(f"DROP TABLE IF EXISTS {table}")
                    conn.execute(f"CREATE TABLE {table} ({ddl})")
                    rows = input_map.get(table) or []
                    if rows:
                        names = ", ".join(f'"{c["name"]}"' for c in spec)
                        placeholders = ", ".join(["%s"] * len(spec))
                        with conn.cursor() as cur:
                            cur.executemany(
                                f"INSERT INTO {table} ({names}) VALUES ({placeholders})",
                                [tuple(_cell_value(row, c) for c in spec) for row in rows],
                            )
                if input_map.get("history"):
                    for stmt in apply_history_dedup_sql("history", dedup_select_sql(cols["history"])):
                        conn.execute(stmt)
                if input_map.get("sensor_history"):
                    for stmt in apply_history_dedup_sql(
                        "sensor_history", dedup_sensor_select_sql(cols["sensor_history"])
                    ):
                        conn.execute(stmt)
                conn.execute("CREATE INDEX IF NOT EXISTS history_eq_ts ON history(equipment_id, timestamp_utc)")
                conn.execute("ANALYZE history")
                timing["postgres_load_ms"] = int((time.time() - t0) * 1000)

                t1 = time.time()
                for rid in target_ids:
                    sql = (rule_sql or {}).get(rid) or self._pack["rules"][rid]["sql"]
                    t_rule = time.perf_counter()
                    try:
                        with conn.cursor() as cur:
                            cur.execute(sql)
                            col_names = [d[0] for d in cur.description]
                            results[rid] = _sanitize_rows(col_names, cur.fetchall())
                    except Exception as exc:
                        errors[f"postgres {rid}"] = str(exc)
                        results[rid] = []
                    rule_ms[rid] = round((time.perf_counter() - t_rule) * 1000, 2)
                timing["postgres_rules_ms"] = int((time.time() - t1) * 1000)
        finally:
            with psycopg.connect(base_url, autocommit=True) as admin:
                admin.execute(
                    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = %s AND pid <> pg_backend_pid()",
                    (dbname,),
                )
                admin.execute(f'DROP DATABASE IF EXISTS "{dbname}"')

        self.raw = {
            "results": {"postgres": results},
            "errors": errors,
            "timing": timing,
            "memory": {"postgres_rss_peak_mb": _peak_rss_mb()},
        }
        self.stats = {
            "wall_s": round(time.time() - t_wall, 3),
            "timing": timing,
            "memory": self.raw["memory"],
            "errors": errors,
            "rule_ms": rule_ms,
        }
        return results

    def close(self) -> None:
        self._dataset = None
        self._prepared_history = None


def timescale_configured() -> bool:
    """True when a disposable TimescaleDB is configured for the tests (never inferred from anything else)."""
    return bool(os.environ.get("PGURL")) and os.environ.get("OPENFDD_TS_TEST_DISPOSABLE") == "1"


class TimescaleAdapter:
    """load(dataset) writes the core rows; run() spawns ``nf-app/timescale/test/parity_run.mjs``.

    ``ingest="si"`` (default) loads the exact same SI fixture as PGlite/SQLite/DuckDB/Postgres.
    ``ingest="native"`` seeds ``public.data`` from ``to_imperial(ds).to_core_rows()`` to test the affine conversion view.
    """

    name = "timescale"

    def __init__(self, plan_only: bool = False, ingest: str = "si"):
        if ingest not in ("si", "native"):
            raise ValueError(ingest)
        self.plan_only = plan_only
        self.ingest = ingest
        self._dir: Path | None = None
        self._in: Path | None = None
        self.stats: dict = {}
        self.raw: dict = {}

    def load(self, dataset) -> None:
        from open_fdd.parity import to_imperial

        self.close()
        if not self.plan_only and not timescale_configured():
            raise RuntimeError("TimescaleAdapter needs PGURL and OPENFDD_TS_TEST_DISPOSABLE=1 (a disposable TimescaleDB)")
        self._dir = Path(tempfile.mkdtemp(prefix="parity_timescale_"))
        self._in = self._dir / "input.json"
        site = "parity"
        src_ds = to_imperial(dataset) if self.ingest == "native" else dataset
        points, samples = src_ds.to_core_rows(site)
        columnar: dict[str, list[list]] = {}
        for _site, key, ts, value in samples:
            cols = columnar.setdefault(key, [[], []])
            cols[0].append(ts)
            cols[1].append(value)
        # the load window starts at each device's actual first row (edge jitter can put it before the nominal t0)
        win_from, win_to = dataset.history_window_ms()
        step = parity_step_seconds(dataset)
        hist = apply_zone_satisfied_fraction_to_history(dataset.history)
        si_history: dict[str, list[dict]] = {}
        for row in hist:
            si_history.setdefault(row["equipment_id"], []).append(row)
        self._in.write_text(json.dumps({
            "site_id": site, "ingest": self.ingest, "step_seconds": step,
            "window": {"from_ms": win_from, "to_ms": win_to},
            "points": points, "samples": columnar, "si_history": si_history, "weather": dataset.weather,
            "utility_interval": dataset.utility_interval, "utility_monthly": dataset.utility_monthly,
            "input_point": dataset.input_point,
            "history_columns": dataset.history_columns}, ensure_ascii=False), encoding="utf-8")

    def loaded_dataset(self, dataset):
        loaded = self.raw.get("loaded_history") or {}
        out = copy.deepcopy(dataset)
        out.__dict__.pop("sensor_history", None)
        cells = {(e, r["ts"]): r for e, rows in loaded.items() for r in rows}
        for row in out.history:
            got = cells.get((row["equipment_id"], row["ts"]))
            if got:
                row.update({k: v for k, v in got.items() if k != "ts"})
        return out

    def run(self, rule_ids: Sequence[str] | None = None) -> dict[str, list[dict]]:
        if self._in is None:
            raise RuntimeError("load(dataset) before run()")
        out = self._dir / "out.json"
        cmd = [node(), str(ROOT / "nf-app/timescale/test/parity_run.mjs"), "--in", str(self._in), "--out", str(out)]
        if self.plan_only:
            cmd.append("--plan-only")
        t0 = time.time()
        proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
        if proc.returncode != 0:
            raise RuntimeError("parity_run.mjs failed: " + proc.stdout + " " + proc.stderr)
        self.raw = json.loads(out.read_text(encoding="utf-8"))
        self.stats = {"wall_s": time.time() - t0, "timing": self.raw.get("timing", {}), "memory": self.raw.get("memory", {}),
                      "errors": self.raw.get("errors", {})}
        results = self.raw.get("results", {})
        return {r: results.get(r, []) for r in rule_ids} if rule_ids else results

    def close(self) -> None:
        if self._dir is not None:
            shutil.rmtree(self._dir, ignore_errors=True)
            self._dir = self._in = None


ADAPTERS = {
    "duckdb": lambda: NodeEngineAdapter("duckdb"),
    "duckdb-py": lambda: DuckDBAdapter(),
    "duckdb-parquet": lambda: DuckDBAdapter(parquet=True),
    "postgres": lambda: PostgresAdapter(),
    "timescale": lambda: TimescaleAdapter(ingest="si"),
}
if datafusion_configured():

    def _datafusion_adapter():
        from open_fdd.parity.datafusion_adapter import DataFusionAdapter

        return DataFusionAdapter(pack_path=PACK_PG_PATH)

    ADAPTERS["datafusion"] = _datafusion_adapter

"""The in-process DuckDB engine adapter of the parity harness (implements :class:`open_fdd.parity.EngineAdapter`).

``DuckDBAdapter`` runs the rendered PostgreSQL rule pack (``open_fdd/data/pack-postgres.json``, a copy of
``sql/fdd/generated/pack-postgres.json``) in Python DuckDB (UTC). It installs ``duckdb_helpers_sql`` from the pack, the same text
the native DuckDB engine installs. Needs ``duckdb`` (the ``duckdb`` or ``notebook`` extra); used by the parity tests and by
:mod:`open_fdd.notebook`. The Node, PostgreSQL and Timescale adapters stay in ``tests/parity/adapters.py``.

``load()`` defers ``zone_satisfied_fraction`` derivation (lazy import). Equipment with no ``zone_air_temperature`` samples
keeps caller-supplied fractions. When zone temperatures are present, derivation uses the pandas twin (``open-fdd[oracle]``).
"""
from __future__ import annotations

import json
import math
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

from open_fdd.parity.history_align import align_select_sql
from open_fdd.parity.history_dedup import (
    apply_history_dedup_sql,
    dedup_select_sql,
    dedup_sensor_select_sql,
    parity_prepared_history,
)

PACK_PG_PATH = Path(__file__).resolve().parents[1] / "data" / "pack-postgres.json"


def _sanitize_value(v: Any) -> Any:
    if isinstance(v, float) and math.isnan(v):
        return None
    return v


def _sanitize_rows(columns: Sequence[str], rows: Sequence[tuple]) -> list[dict]:
    out = []
    for row in rows:
        rec = {}
        for col, val in zip(columns, row):
            rec[col] = _sanitize_value(val)
        out.append(rec)
    return out


def _table_columns(pack: dict, dataset) -> dict[str, list[dict]]:
    out = {t: [dict(c) for c in cols] for t, cols in pack["contract"].items()}
    have = {c["name"] for c in out["history"]}
    for c in dataset.history_columns:
        if c["name"] not in have:
            out["history"].append({"name": c["name"], "type": "text" if c["type"] == "text" else "double"})
            have.add(c["name"])
    return out


def _cell_value(row: dict, col: dict) -> Any:
    key = "ts" if col["name"] == "timestamp_utc" else col["name"]
    raw = row.get(key)
    if raw is None:
        return None
    if col["type"] == "timestamp":
        return datetime.fromtimestamp(float(raw) / 1000.0, tz=timezone.utc)
    if col["type"] == "text":
        return str(raw)
    val = float(raw)
    if col["name"] == "electric_energy":
        # NaN stays non-NULL so util_bas_raw rejects it; ±inf must not survive to MAX dedup.
        if math.isnan(val):
            return val
        if not math.isfinite(val):
            return None
    return None if math.isnan(val) else val


def _peak_rss_mb() -> float:
    if os.name == "nt":
        return 0.0
    import resource
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return round(rss / (1048576.0 if sys.platform == "darwin" else 1024.0), 1)


class DuckDBAdapter:
    """Runs the PostgreSQL rule pack in DuckDB (UTC) with ``pack['duckdb_helpers_sql']``."""

    name = "duckdb"

    def __init__(self, parquet: bool = False, pack_path: Path | None = None):
        # parquet=True: every input table is written to a Parquet file and the rules read it back through
        # read_parquet (the "data lake" path: Parquet files queried in place by DuckDB, values still SI).
        self.parquet = parquet
        self.pack_path = Path(pack_path) if pack_path else PACK_PG_PATH
        if parquet:
            self.name = "duckdb-parquet"
        self._tmp = None
        self._conn = None
        self._pack: dict | None = None
        self.stats: dict = {}
        self.raw: dict = {}
        self._load_ms: int = 0

    def load(self, dataset) -> None:
        import duckdb

        self.close()
        self._pack = json.loads(self.pack_path.read_text(encoding="utf-8"))
        self._conn = duckdb.connect(":memory:")
        self._conn.execute("SET TimeZone = 'UTC'")
        helpers = self._pack.get("duckdb_helpers_sql") or ""
        if not str(helpers).strip():
            raise RuntimeError("pack-postgres.json has no duckdb_helpers_sql (rebuild scripts/nf/build_sql_pack.py)")
        self._conn.execute(helpers)

        t0 = time.time()
        cols = _table_columns(self._pack, dataset)
        history = parity_prepared_history(dataset.history)
        input_map = {
            "history": history,
            "weather": dataset.weather,
            "sensor_history": dataset.sensor_history,
            "sweep_series": getattr(dataset, "sweep_series", []),
            "utility_interval": dataset.utility_interval,
            "utility_monthly": dataset.utility_monthly,
            "input_point": getattr(dataset, "input_point", None) or [],
        }
        duck_type = {"double": "DOUBLE", "text": "VARCHAR", "timestamp": "TIMESTAMPTZ"}
        for table, spec in cols.items():
            ddl = ", ".join(f'"{c["name"]}" {duck_type[c["type"]]}' for c in spec)
            self._conn.execute(f"DROP TABLE IF EXISTS {table}")
            self._conn.execute(f"CREATE TABLE {table} ({ddl})")
            rows = input_map.get(table) or []
            if rows:
                # One INSERT of typed column lists (UNNEST zips them row by row), not executemany: the same values
                # and NULLs, about 25x faster, so the bench and the parity runs are not dominated by loading.
                names = ", ".join(f'"{c["name"]}"' for c in spec)
                columns = [[_cell_value(row, c) for row in rows] for c in spec]
                unnest = ", ".join(f"UNNEST(${i + 1}::{duck_type[c['type']]}[])" for i, c in enumerate(spec))
                self._conn.execute(f"INSERT INTO {table} ({names}) SELECT {unnest}", columns)
            if table == "history" and rows:
                select_sql = dedup_select_sql(spec)
                self._conn.execute(f"CREATE OR REPLACE TABLE {table} AS {select_sql}")
                self._conn.execute(f"CREATE OR REPLACE TABLE {table} AS {align_select_sql(spec)}")
            elif table == "sensor_history" and rows:
                select_sql = dedup_sensor_select_sql(spec)
                self._conn.execute(f"CREATE OR REPLACE TABLE {table} AS {select_sql}")
            if self.parquet:
                import tempfile

                if self._tmp is None:
                    self._tmp = tempfile.TemporaryDirectory(prefix="ofdd-parquet-")
                f = Path(self._tmp.name, f"{table}.parquet").as_posix()
                self._conn.execute(f"COPY {table} TO '{f}' (FORMAT parquet)")
                self._conn.execute(f"DROP TABLE {table}")
                self._conn.execute(f"CREATE VIEW {table} AS SELECT * FROM read_parquet('{f}')")
        self._load_ms = int((time.time() - t0) * 1000)

    def run(self, rule_ids: Sequence[str] | None = None, rule_sql: dict | None = None) -> dict[str, list[dict]]:
        if self._conn is None or self._pack is None:
            raise RuntimeError("load(dataset) before run()")
        target_ids = list(rule_ids) if rule_ids else list(self._pack["rules"].keys())
        results: dict[str, list[dict]] = {}
        errors: dict[str, str] = {}
        rule_ms: dict[str, float] = {}
        t0 = time.time()
        for rid in target_ids:
            sql = (rule_sql or {}).get(rid) or self._pack["rules"][rid]["sql"]
            t_rule = time.perf_counter()
            try:
                cur = self._conn.execute(sql)
                cols = [d[0] for d in cur.description]
                results[rid] = _sanitize_rows(cols, cur.fetchall())
            except Exception as exc:
                errors[f"duckdb {rid}"] = str(exc)
                results[rid] = []
            rule_ms[rid] = round((time.perf_counter() - t_rule) * 1000, 2)
        rules_ms = int((time.time() - t0) * 1000)
        self.raw = {
            "results": {"duckdb": results},
            "errors": errors,
            "timing": {"duckdb_load_ms": self._load_ms, "duckdb_rules_ms": rules_ms},
            "memory": {"duckdb_rss_peak_mb": _peak_rss_mb()},
        }
        self.stats = {
            "wall_s": (self._load_ms + rules_ms) / 1000.0,
            "timing": self.raw["timing"],
            "memory": self.raw["memory"],
            "errors": errors,
            "rule_ms": rule_ms,
        }
        return results

    def sql(self, statement: str) -> list[dict]:
        """Run one statement on the loaded connection (timeline SQL, correlation)."""
        if self._conn is None:
            raise RuntimeError("load(dataset) before sql()")
        cur = self._conn.execute(statement)
        if not cur.description:
            return []
        cols = [d[0] for d in cur.description]
        return _sanitize_rows(cols, cur.fetchall())

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None
        if self._tmp is not None:
            self._tmp.cleanup()
            self._tmp = None

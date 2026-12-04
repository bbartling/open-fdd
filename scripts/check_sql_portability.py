#!/usr/bin/env python3
"""SQL portability check: every rule of the shipped pack must transpile from PostgreSQL to each target dialect.

The rules are written once, in portable PostgreSQL (sql/fdd/postgres/rules, rendered into
sql/fdd/generated/pack-postgres.json). This check parses each rendered rule with sqlglot and generates it for every
target with ``unsupported_level=RAISE``, so a construct a target cannot express fails here instead of on a customer's
warehouse. It proves the SQL translates. It does not prove that the translation runs or gives the same answer; that
is the job of the execution legs (DuckDB, PostgreSQL, Timescale, and later SQLite and DataFusion).

    python scripts/check_sql_portability.py            # report and exit 1 on any failure
    python scripts/check_sql_portability.py --md out.md

Two kinds of finding are expected and listed explicitly below, so anything new fails:
- HELPERS: functions the pack defines itself (``helpers_sql`` / ``duckdb_helpers_sql``). A target needs its own
  definition of each before the rules run there.
- NOT_NULL_ORDER_KEYS: window ORDER BY keys that are never NULL. PostgreSQL sorts NULLs last and BigQuery or SQL Server
  sort them first, so a window ordered by a key that can be NULL may give a different answer per engine. Every other
  window ORDER BY key fails the check. For a listed key the placement cannot change a result, so the check uses the
  target's default.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACK = ROOT / "sql" / "fdd" / "generated" / "pack-postgres.json"
SQLGLOT_VERSION = "30.33.0"

# Spark and Databricks cover the lakehouse, Snowflake/BigQuery the cloud warehouses, Trino/Athena the query engines over
# Parquet, ClickHouse the column store, SQL Server the Microsoft shops, and DuckDB and SQLite the embedded engines.
# MySQL is out of scope (owner, 2026-12-03).
TARGETS = ("duckdb", "sqlite", "spark", "databricks", "snowflake", "bigquery", "trino", "clickhouse", "tsql")

HELPERS = {
    "try_double": "numeric cast that yields NULL instead of failing (helpers_sql); TRY_CAST(x AS DOUBLE) on most targets",
    "mask_sweep_val": "sensor-sweep value mask (helpers_sql)",
    "sweep_assessable_sql_role": "per (role, unit) sweep assessability, evaluated once per pair (helpers_sql)",
}

NOT_NULL_ORDER_KEYS = {
    "timestamp_utc": "input contract: every history and weather row has a timestamp",
    "src.timestamp_utc": "the same column through an alias",
    "epoch_seconds": "derived from timestamp_utc",
    "epoch_s": "derived from timestamp_utc",
    "stream_kind": "a literal 0/1 tag the sensor sweeps attach to each stream",
    "discharge_air_volume_flow_rate": "FILTER-LOAD ranks it only WHERE discharge_air_volume_flow_rate IS NOT NULL",
    "effort": "FILTER-LOAD ranks it only WHERE effort IS NOT NULL",
}


def _target_nulls_first(dialect, desc: bool) -> bool:
    """Whether ``dialect`` puts NULLs first for this sort direction when no NULLS clause is written."""
    ordering = dialect.NULL_ORDERING
    if ordering == "nulls_are_first":
        return True
    if ordering == "nulls_are_last":
        return False
    small = ordering == "nulls_are_small"
    return small != bool(desc)


def check(pack: dict) -> dict:
    import sqlglot
    from sqlglot import exp
    from sqlglot.dialects.dialect import Dialect
    from sqlglot.errors import ErrorLevel

    out = {"sqlglot": sqlglot.__version__, "targets": list(TARGETS), "rules": {}, "errors": []}
    for rid in sorted(pack["rules"]):
        sql = pack["rules"][rid]["sql"]
        entry = {"helpers": [], "unknown_functions": [], "nullable_order_keys": [], "targets": {}}
        try:
            trees = [t for t in sqlglot.parse(sql, read="postgres") if t is not None]
        except Exception as exc:  # noqa: BLE001 - report every parse failure, not just the first
            entry["parse_error"] = f"{type(exc).__name__}: {str(exc).splitlines()[0]}"
            out["rules"][rid] = entry
            out["errors"].append(f"{rid}: does not parse as PostgreSQL")
            continue
        names = sorted({a.name.lower() for t in trees for a in t.find_all(exp.Anonymous)})
        entry["helpers"] = [n for n in names if n in HELPERS]
        entry["unknown_functions"] = [n for n in names if n not in HELPERS]
        for n in entry["unknown_functions"]:
            out["errors"].append(f"{rid}: function {n}() is neither SQL that sqlglot knows nor a listed pack helper")
        nullable = sorted({od.this.sql("postgres") for t in trees for w in t.find_all(exp.Window)
                           if w.args.get("order") for od in w.args["order"].expressions
                           if od.this.sql("postgres") not in NOT_NULL_ORDER_KEYS})
        entry["nullable_order_keys"] = nullable
        # sqlglot is not a reliable guard here: for ROW_NUMBER it writes NULLS LAST, for a windowed SUM it only logs a
        # warning and drops it. So any window ordered by a key that is not declared NOT NULL fails on its own.
        for key in nullable:
            out["errors"].append(f"{rid}: window ORDER BY {key}, which may be NULL; NULL order differs between engines "
                                 "(filter it IS NOT NULL and add it to NOT_NULL_ORDER_KEYS with the reason)")
        for target in TARGETS:
            dialect = Dialect.get_or_raise(target)
            try:
                parts = []
                for tree in trees:
                    tree = tree.copy()
                    for od in tree.find_all(exp.Ordered):
                        if od.this.sql("postgres") in NOT_NULL_ORDER_KEYS:
                            od.set("nulls_first", _target_nulls_first(dialect, od.args.get("desc")))
                    parts.append(tree.sql(dialect=dialect, unsupported_level=ErrorLevel.RAISE))
                entry["targets"][target] = "ok"
            except Exception as exc:  # noqa: BLE001
                msg = str(exc).splitlines()[0] if str(exc) else type(exc).__name__
                entry["targets"][target] = f"{type(exc).__name__}: {msg}"
                out["errors"].append(f"{rid} -> {target}: {msg}")
        out["rules"][rid] = entry
    return out


def markdown(rep: dict) -> str:
    rules = rep["rules"]
    lines = [f"# SQL portability (sqlglot {rep['sqlglot']})", "",
             f"{len(rules)} rules from `sql/fdd/generated/pack-postgres.json`, read as PostgreSQL.", "",
             "| Target | Rules that transpile |", "|---|---|"]
    for t in rep["targets"]:
        ok = sum(1 for e in rules.values() if e.get("targets", {}).get(t) == "ok")
        lines.append(f"| {t} | {ok} / {len(rules)} |")
    helpers = Counter(h for e in rules.values() for h in e["helpers"])
    lines += ["", "Pack helpers a target must define first:", ""]
    lines += [f"- `{h}()` in {n} rules: {HELPERS[h]}" for h, n in sorted(helpers.items())] or ["- none"]
    if rep["errors"]:
        lines += ["", "Failures:", ""] + [f"- {e}" for e in rep["errors"]]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pack", type=Path, default=PACK)
    ap.add_argument("--md", type=Path, help="write the markdown report here (default: stdout)")
    ap.add_argument("--json", type=Path, help="write the full JSON report here")
    args = ap.parse_args(argv)
    try:
        import sqlglot
    except ImportError:
        print(f"sqlglot is required: pip install sqlglot=={SQLGLOT_VERSION}", file=sys.stderr)
        return 2
    if sqlglot.__version__ != SQLGLOT_VERSION:
        print(f"warning: sqlglot {sqlglot.__version__}, the check is pinned to {SQLGLOT_VERSION}", file=sys.stderr)
    rep = check(json.loads(args.pack.read_text(encoding="utf-8")))
    md = markdown(rep)
    if args.md:
        args.md.write_text(md, encoding="utf-8")
    else:
        sys.stdout.write(md)
    if args.json:
        args.json.write_text(json.dumps(rep, indent=2) + "\n", encoding="utf-8")
    print(f"portability: {len(rep['rules'])} rules x {len(TARGETS)} targets, {len(rep['errors'])} failures",
          file=sys.stderr)
    return 1 if rep["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())

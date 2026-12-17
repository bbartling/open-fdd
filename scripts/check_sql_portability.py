#!/usr/bin/env python3
"""SQL portability check: every rule of the shipped pack must transpile from PostgreSQL to each target dialect.

The rules are written once, in portable PostgreSQL (sql/fdd/postgres/rules, rendered into
sql/fdd/generated/pack-postgres.json). The same check covers ``fault_correlation_sql`` when the pack
ships it (``sql/fdd/fault_correlation.sql``); its window keys are ``ts_start`` and ``ts_end``, already
filtered ``IS NOT NULL``. This check parses each rendered rule with sqlglot and generates it for every
target with ``unsupported_level=RAISE``, so a construct a target cannot express fails here instead of on a customer's
warehouse. It proves the SQL translates. It does not prove that the translation gives the same answer; parity does.
Targets in ``EXECUTE_TARGETS`` also run the transpiled SQL on an in-memory engine with empty scratch tables. Only
``no such function`` / ``no such aggregate`` failures count (#1896); syntax and type errors are ignored because that
leg is not a second transpile gate. The deny-lists below still catch functions a target is known to lack when sqlglot
prints them without complaining.

    python scripts/check_sql_portability.py            # report and exit 1 on any failure
    python scripts/check_sql_portability.py --md out.md

Two kinds of finding are expected and listed explicitly below, so anything new fails:
- HELPERS: functions the pack defines itself (``helpers_sql`` / ``duckdb_helpers_sql``). A target needs its own
  definition of each before the rules run there.
- NOT_NULL_ORDER_KEYS: window ORDER BY keys that are never NULL. PostgreSQL sorts NULLs last and BigQuery or SQL Server
  sort them first, so a window ordered by a key that can be NULL may give a different answer per engine. Every other
  window ORDER BY key fails the check. For a listed key the placement cannot change a result, so the check uses the
  target's default.

Two deny-lists name functions and constructs a target lacks even though sqlglot prints them without complaint (found in
#1894: ``BOOL_OR`` passed for SQLite, which has no such function). They match function nodes on the sqlglot AST, never
text, so a comment or a string literal does not trigger them. Each entry carries the reason (the engine's documented
function list). A name that is not certain for an engine is left out.
- DENY_TARGET: checked on the SQL printed for the target (re-parsed in the target's dialect). Catches what survives
  the transpile, for example ``EVERY`` on SQLite or ``LOGICAL_OR`` (sqlglot's SQL Server output) on SQL Server.
- DENY_SOURCE: checked on the rule as written. For constructs sqlglot rewrites into something else for the target
  (SQLite ``BOOL_OR`` becomes ``MAX(x)``), but the rule is run as written by the execution legs, so it must not use them.
The names are ``BOOL_OR``, ``BOOL_AND`` (also what ``LOGICAL_OR``/``LOGICAL_AND`` parse to), any other function name,
and ``FILTER`` for the aggregate ``FILTER (WHERE ...)`` clause.

Join shape (#1927): a JOIN whose ON clause contains ``OR``, or an expression over columns of both sides (arithmetic or a
function, for example ``EXTRACT(EPOCH FROM (h.ts - w.ts)) <= n``), fails. No engine can plan that as a hash, merge or
IE join, so it runs as a nested loop over both inputs (the six weather rules spent about 90 % of their time there).
Plain comparisons between columns (``=``, ``IS NOT DISTINCT FROM``, ``<``, ``>=``) are fine. Write an as-of lookup as a
window instead (#1929). This check also reads ``sql/analytics/*.sql``, with each ``{placeholder}`` replaced by a stub
(ANALYTICS_STUBS) only so the file parses; the analytics SQL is not transpiled per target here.
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACK = ROOT / "sql" / "fdd" / "generated" / "pack-postgres.json"
ANALYTICS = ROOT / "sql" / "analytics"
SQLGLOT_VERSION = "30.33.0"

# Spark and Databricks cover the lakehouse, Snowflake/BigQuery the cloud warehouses, Trino/Athena the query engines over
# Parquet, ClickHouse the column store, SQL Server the Microsoft shops, and DuckDB and SQLite the embedded engines.
# MySQL is out of scope (owner, 2026-12-03).
TARGETS = ("duckdb", "sqlite", "spark", "databricks", "snowflake", "bigquery", "trino", "clickhouse", "tsql")

# After a clean sqlglot transpile, run the printed SQL here to catch functions the engine lacks that
# sqlglot still prints (#1896). Only SQLite uses the stdlib driver in CI; extend when another target is cheap.
EXECUTE_TARGETS = frozenset({"sqlite"})
SQLITE_EXECUTE_MIN_VERSION = (3, 30, 0)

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
    "history_epoch": "SV-FLATLINE: EXTRACT(EPOCH FROM timestamp_utc) after WHERE timestamp_utc IS NOT NULL",
    "stream_kind": "a literal 0/1 tag the sensor sweeps attach to each stream",
    "asof_kind": "a literal 0/1 tag in the weather as-of union (weather 0, history 1; #1927)",
    "discharge_air_volume_flow_rate": "FILTER-LOAD ranks it only WHERE discharge_air_volume_flow_rate IS NOT NULL",
    "effort": "FILTER-LOAD ranks it only WHERE effort IS NOT NULL",
}

# fault_correlation.sql windows only the rows that already passed WHERE ts_start/ts_end IS NOT NULL.
# These names stay off the global list so a rule that orders by a nullable ts_start still fails.
CORRELATION_ORDER_KEYS = {
    "ts_start": "fault_correlation.sql: the window reads bounded, which keeps ts_start IS NOT NULL",
    "ts_end": "fault_correlation.sql: the window reads bounded, which keeps ts_end IS NOT NULL",
}

# Functions a target lacks, checked on the SQL printed for the target. Reasons cite each engine's function list.
DENY_TARGET = {
    "sqlite": {
        "EVERY": "SQLite: no EVERY aggregate (sqlite.org/lang_aggfunc.html lists avg, count, max, min, sum, total, ...)",
    },
    "tsql": {
        "BOOL_OR": "SQL Server: no BOOL_OR or LOGICAL_OR aggregate (use MAX(CASE ... THEN 1 ELSE 0 END) = 1)",
        "BOOL_AND": "SQL Server: no BOOL_AND or LOGICAL_AND aggregate (use MIN(CASE ... THEN 1 ELSE 0 END) = 1)",
        "EVERY": "SQL Server: no EVERY aggregate",
        "FILTER": "SQL Server: no aggregate FILTER (WHERE ...) clause",
    },
    "bigquery": {
        "EVERY": "BigQuery: no EVERY aggregate (LOGICAL_AND is the name there)",
        "FILTER": "BigQuery: no aggregate FILTER (WHERE ...) clause (COUNTIF or CASE instead)",
    },
}

# Functions a target lacks that sqlglot rewrites for it, so the printed SQL looks fine; checked on the rule as written.
DENY_SOURCE = {
    "sqlite": {
        "BOOL_OR": "SQLite: no BOOL_OR aggregate; sqlglot's MAX(x) rewrite is not what the SQLite parity leg runs (#1894)",
        "BOOL_AND": "SQLite: no BOOL_AND aggregate; sqlglot's MIN(x) rewrite is not what the SQLite parity leg runs (#1894)",
    },
}


# Stubs for the renderer placeholders of sql/analytics, used only to parse the files for the join-shape check. A filter
# placeholder is a suffix (" AND ..."), so it becomes empty; a list or CASE body gets a minimal valid fragment.
ANALYTICS_STUBS = {
    "bin_cases": "WHEN 1 = 1 THEN 0",
    "candidates": "SELECT 'x' AS equipment_id, 0 AS tier, 0 AS alt, 'x' AS point_key, 'on' AS kind, 0.0 AS thr WHERE 1 = 0",
    "motor_roles": "'x'", "proof_roles": "'x'", "roles": "'x'", "status_roles": "'x'",
    "placeholders": "'x'", "oats": "SELECT 'x' AS equipment_id, 'x' AS point_key WHERE 1 = 0",
    "gates": "SELECT 'x' AS equipment_id, 'x' AS point_key WHERE 1 = 0",
    "weeks": "SELECT 'x' AS equipment_id, 0 AS week_ms WHERE 1 = 0",
    "occ": "SELECT 'x' AS equipment_id, 0 AS start_ms, 0 AS end_ms WHERE 1 = 0",
    "site_id": "'x'",
    "use_filter": "0",  # a 0/1 flag, not a filter suffix
    "ts_ms": "0",
    "family_case": "'x'",
    "lo": "0.0",
    "hi": "0.0",
    "min_valid": "1",
    "max_gap_ms": "3600000",
    "cap_ms": "1",
    "max_weeks": "52",
    "use_occ": "0",
}

def _stub(name: str) -> str:
    """Parse-only stand-in for an analytics placeholder: a ``*_filter`` suffix is empty, a listed name gets its stub."""
    if name in ANALYTICS_STUBS:
        return ANALYTICS_STUBS[name]
    return "" if "filter" in name.split("_") else "0"


# Comparison and boolean nodes that do not, on their own, stop a hash/merge/IE join (OR is checked separately).
_JOIN_OK = ("EQ", "NullSafeEQ", "NEQ", "GT", "GTE", "LT", "LTE", "And", "Or", "Not", "Is", "Paren")


def join_shape_errors(name: str, trees) -> list[str]:
    """Joins that can only run as a nested loop: ON with OR, or an expression over columns of both sides (#1927)."""
    from sqlglot import exp
    ok = tuple(getattr(exp, n) for n in _JOIN_OK)
    errors = []
    for tree in trees:
        for join in tree.find_all(exp.Join):
            on = join.args.get("on")
            if on is None:
                continue
            if any(True for _ in on.find_all(exp.Or)):
                errors.append(f"{name}: JOIN ... ON with OR ({on.sql('postgres')[:80]}) runs as a nested loop; "
                              "write the as-of lookup as a window (#1929)")
                continue
            for node in on.find_all(exp.Func, exp.Binary):
                if isinstance(node, ok):
                    continue
                if len({c.table for c in node.find_all(exp.Column) if c.table}) >= 2:
                    errors.append(f"{name}: JOIN ... ON computes over both sides ({node.sql('postgres')[:80]}), "
                                  "which runs as a nested loop; move it to the projection or a WHERE (#1927)")
                    break
    return errors


def check_analytics(folder: Path = ANALYTICS) -> list[str]:
    """Join-shape check over sql/analytics/*.sql (placeholders stubbed so each file parses)."""
    import re
    import sys

    import sqlglot

    sys.path.insert(0, str(ROOT / "sql" / "analytics"))
    import render_analytics  # noqa: WPS433

    errors = []
    for path in sorted(folder.glob("*.sql")):
        name = f"sql/analytics/{path.name}"
        try:
            expanded = render_analytics.expand_includes(path.read_text(encoding="utf-8"), path.stem)
        except ValueError as exc:
            errors.append(f"{name}: fragment include error ({exc})")
            continue
        sql = re.sub(r"\{([a-z_]+)\}", lambda m: _stub(m.group(1)), expanded)
        try:
            trees = [t for t in sqlglot.parse(sql, read="postgres") if t is not None]
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{name}: does not parse as PostgreSQL with stubbed placeholders ({str(exc).splitlines()[0]})")
            continue
        errors += join_shape_errors(name, trees)
    return errors


def _pack_helper_sql_name(name: str) -> bool:
    """True when SQLite reports a missing function the pack defines in helpers_sql (target must install it)."""
    base = name.strip('"').lower().rsplit(".", 1)[-1]
    return base in HELPERS


def _sqlite_execute_probe(sql: str, contract: dict) -> str | None:
    """Run sqlglot's SQLite SQL on empty scratch tables; return text when the engine lacks a function."""
    if sqlite3.sqlite_version_info < SQLITE_EXECUTE_MIN_VERSION:
        return None
    db = sqlite3.connect(":memory:")
    try:
        for table, cols in contract.items():
            decl = ", ".join(f'"{c["name"]}" {"TEXT" if c["type"] == "text" else "REAL"}' for c in cols)
            db.execute(f"CREATE TABLE {table} ({decl})")
        db.execute(sql)
    except sqlite3.Error as exc:
        msg = str(exc)
        lower = msg.lower()
        if "no such function" not in lower and "no such aggregate" not in lower:
            return None
        m = re.search(r"no such (?:aggregate )?function: ([^:]+)", msg, re.I)
        fn = m.group(1).strip() if m else ""
        if fn and _pack_helper_sql_name(fn):
            return None
        return msg
    finally:
        db.close()
    return None


def _function_names(tree) -> set[str]:
    """Function names (upper case) in a parsed statement; ``FILTER`` for an aggregate FILTER clause."""
    from sqlglot import exp
    names = set()
    for node in tree.find_all(exp.Func):
        if isinstance(node, exp.LogicalOr):
            names.add("BOOL_OR")
        elif isinstance(node, exp.LogicalAnd):
            names.add("BOOL_AND")
        elif isinstance(node, exp.Anonymous):
            names.add(node.name.upper())
        else:
            names.add(node.sql_name().upper())
    if any(True for _ in tree.find_all(exp.Filter)):
        names.add("FILTER")
    return names


def _target_nulls_first(dialect, desc: bool) -> bool:
    """Whether ``dialect`` puts NULLs first for this sort direction when no NULLS clause is written."""
    ordering = dialect.NULL_ORDERING
    if ordering == "nulls_are_first":
        return True
    if ordering == "nulls_are_last":
        return False
    small = ordering == "nulls_are_small"
    return small != bool(desc)


def statement_errors(name: str, sql: str, not_null_keys: dict, contract: dict | None = None) -> tuple[dict, list[str]]:
    """Parse one PostgreSQL statement and transpile it. Returns the report entry and the failure lines."""
    import sqlglot
    from sqlglot import exp
    from sqlglot.dialects.dialect import Dialect
    from sqlglot.errors import ErrorLevel

    errors: list[str] = []
    entry = {"helpers": [], "unknown_functions": [], "nullable_order_keys": [], "targets": {}}
    try:
        trees = [t for t in sqlglot.parse(sql, read="postgres") if t is not None]
    except Exception as exc:  # noqa: BLE001 - report every parse failure, not just the first
        entry["parse_error"] = f"{type(exc).__name__}: {str(exc).splitlines()[0]}"
        errors.append(f"{name}: does not parse as PostgreSQL")
        return entry, errors
    names = sorted({a.name.lower() for t in trees for a in t.find_all(exp.Anonymous)})
    entry["helpers"] = [n for n in names if n in HELPERS]
    entry["unknown_functions"] = [n for n in names if n not in HELPERS]
    for n in entry["unknown_functions"]:
        errors.append(f"{name}: function {n}() is neither SQL that sqlglot knows nor a listed pack helper")
    nullable = sorted({od.this.sql("postgres") for t in trees for w in t.find_all(exp.Window)
                       if w.args.get("order") for od in w.args["order"].expressions
                       if od.this.sql("postgres") not in not_null_keys})
    entry["nullable_order_keys"] = nullable
    # sqlglot is not a reliable guard here: for ROW_NUMBER it writes NULLS LAST, for a windowed SUM it only logs a
    # warning and drops it. So any window ordered by a key that is not declared NOT NULL fails on its own.
    for key in nullable:
        errors.append(f"{name}: window ORDER BY {key}, which may be NULL; NULL order differs between engines "
                      "(filter it IS NOT NULL and add it to NOT_NULL_ORDER_KEYS with the reason)")
    errors += join_shape_errors(name, trees)
    written = set().union(*(_function_names(t) for t in trees)) if trees else set()
    for target in TARGETS:
        dialect = Dialect.get_or_raise(target)
        for fn, why in DENY_SOURCE.get(target, {}).items():
            if fn in written:
                errors.append(f"{name} -> {target}: {fn}() is not available ({why})")
        try:
            parts = []
            for tree in trees:
                tree = tree.copy()
                for od in tree.find_all(exp.Ordered):
                    if od.this.sql("postgres") in not_null_keys:
                        od.set("nulls_first", _target_nulls_first(dialect, od.args.get("desc")))
                parts.append(tree.sql(dialect=dialect, unsupported_level=ErrorLevel.RAISE))
            entry["targets"][target] = "ok"
            deny = DENY_TARGET.get(target, {})
            if deny:
                printed = set().union(*(_function_names(sqlglot.parse_one(p, read=dialect)) for p in parts))
                for fn in sorted(printed & deny.keys()):
                    entry["targets"][target] = f"denied: {fn}"
                    errors.append(f"{name} -> {target}: {fn}() is not available ({deny[fn]})")
            if (
                target in EXECUTE_TARGETS
                and contract is not None
                and entry["targets"].get(target) == "ok"
            ):
                run_err = _sqlite_execute_probe("\n".join(parts), contract) if target == "sqlite" else None
                if run_err:
                    entry["targets"][target] = f"execute: {run_err.splitlines()[0]}"
                    errors.append(f"{name} -> {target}: {run_err.splitlines()[0]}")
        except Exception as exc:  # noqa: BLE001
            msg = str(exc).splitlines()[0] if str(exc) else type(exc).__name__
            entry["targets"][target] = f"{type(exc).__name__}: {msg}"
            errors.append(f"{name} -> {target}: {msg}")
    return entry, errors


def check(pack: dict) -> dict:
    import sqlglot

    contract = pack.get("contract") or {}
    out = {"sqlglot": sqlglot.__version__, "targets": list(TARGETS), "rules": {}, "errors": []}
    for rid in sorted(pack["rules"]):
        entry, errors = statement_errors(rid, pack["rules"][rid]["sql"], NOT_NULL_ORDER_KEYS, contract)
        out["rules"][rid] = entry
        out["errors"] += errors
    extra = pack.get("fault_correlation_sql")
    if isinstance(extra, str) and extra.strip():
        _, errors = statement_errors(
            "fault_correlation", extra, {**NOT_NULL_ORDER_KEYS, **CORRELATION_ORDER_KEYS}, contract,
        )
        out["errors"] += errors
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
    rep["errors"] += check_analytics()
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

#!/usr/bin/env python3
"""Copy the role catalog data the PyPI package ships into ``open_fdd/data/``.

The package must not import from ``nf-app/`` (a wheel has no checkout), so the files it needs are
copied here from their single source of truth:

    sql/fdd/generated/fdd-catalog.json  ->  open_fdd/data/fdd-catalog.json   (role -> NF classes/markers, rules)
    sql/fdd/role_scales.json        ->  open_fdd/data/role_scales.json   (role -> declared scale)
    sql/fdd/role_map.json           ->  open_fdd/data/role_map.json      (SQL role -> pandas Haystack column)
    sql/fdd/generated/pack-postgres.json -> open_fdd/data/pack-postgres.json  (rule SQL; open_fdd.notebook, DuckDB adapter)
    sql/fdd/tuning_catalog.json     ->  open_fdd/data/tuning_catalog.json (tuning defaults and units; open_fdd.notebook)

and builds one derived file for the parity harness (``open_fdd.parity``):

    sql/fdd/generated/pack-postgres.json (contract.history) + sql/fdd/tuning_catalog.json (confirm_min defaults)
                                    ->  open_fdd/data/parity_contract.json

    python scripts/nf/sync_pypi_data.py            # copy
    python scripts/nf/sync_pypi_data.py --check    # exit 1 when a copy is missing or stale (CI)
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PAIRS = [
    ("sql/fdd/generated/fdd-catalog.json", "open_fdd/data/fdd-catalog.json"),
    ("sql/fdd/role_scales.json", "open_fdd/data/role_scales.json"),
    ("sql/fdd/role_map.json", "open_fdd/data/role_map.json"),
    # the motor-family weekly run hours (#1857): the one family list and its SQL, used by open_fdd.analytics.motor_runtime
    ("sql/analytics/motor_roles.json", "open_fdd/data/motor_roles.json"),
    ("sql/analytics/motor_weekly_runtime.sql", "open_fdd/data/motor_weekly_runtime.sql"),
    ("sql/analytics/motor_weekly_runtime_skipped.sql", "open_fdd/data/motor_weekly_runtime_skipped.sql"),
    # the site zone fraction of SCHED-MOTOR-OFFHRS: open_fdd.analytics.sql_zone_fraction
    ("sql/analytics/zone_satisfied_fraction.sql", "open_fdd/data/zone_satisfied_fraction.sql"),
    # the Overview all-zones percentile band: open_fdd.analytics.sql_zone_band
    ("sql/analytics/zone_percentile_band.sql", "open_fdd/data/zone_percentile_band.sql"),
    # the notebook API (open_fdd.notebook, #1958): the rule SQL pack and the tuning defaults and units, so a notebook
    # needs no checkout
    ("sql/fdd/generated/pack-postgres.json", "open_fdd/data/pack-postgres.json"),
    ("sql/fdd/tuning_catalog.json", "open_fdd/data/tuning_catalog.json"),
    # post-rule sensor-fault correlation SELECT (open_fdd.correlation)
    ("sql/fdd/fault_correlation.sql", "open_fdd/data/fault_correlation.sql"),
]


def parity_contract() -> bytes:
    """History columns of the SQL input contract and each rule's default confirm_min, for open_fdd.parity."""
    pack = json.loads((ROOT / "sql/fdd/generated/pack-postgres.json").read_text(encoding="utf-8"))
    tuning = json.loads((ROOT / "sql/fdd/tuning_catalog.json").read_text(encoding="utf-8"))
    cols = [{"name": c["name"], "type": c["type"]} for c in pack["contract"]["history"]
            if c["name"] not in ("equipment_id", "timestamp_utc")]
    def default_confirm_min(r):
        # #1671: a rule whose confirm delay is a fixed internal constant keeps that value
        if "confirm_min" in r["parameters"]:
            return float(r["parameters"]["confirm_min"].get("default", 0.0))
        return float((r.get("internal_constants") or {}).get("CONFIRM_SECONDS", 0.0)) / 60.0
    confirm = {r["rule_id"]: default_confirm_min(r) for r in sorted(tuning["rules"], key=lambda r: r["rule_id"])}
    doc = {"_doc": "Derived by scripts/nf/sync_pypi_data.py. history_columns = SQL input contract (history table, "
                   "without equipment_id/timestamp_utc); confirm_min = default confirm delay in minutes per rule.",
           "history_columns": cols, "confirm_min": confirm}
    return (json.dumps(doc, indent=1, ensure_ascii=True) + "\n").encode("utf-8")


def rule_authored_sql() -> bytes:
    """Per-rule authored ``postgres/rules/*.sql`` text (includes intact) for notebooks and docs links (#2036)."""
    rules_dir = ROOT / "sql" / "fdd" / "postgres" / "rules"
    tuning = json.loads((ROOT / "sql" / "fdd" / "tuning_catalog.json").read_text(encoding="utf-8"))
    rules: dict[str, dict] = {}
    for r in sorted(tuning["rules"], key=lambda x: x["rule_id"]):
        rid, fname = r["rule_id"], r["sql_file"]
        path = rules_dir / fname
        if not path.is_file():
            raise SystemExit(f"missing authored SQL for {rid}: sql/fdd/postgres/rules/{fname}")
        rules[rid] = {"file": fname, "sql": path.read_text(encoding="utf-8").replace("\r\n", "\n")}
    doc = {
        "_doc": "Derived by scripts/nf/sync_pypi_data.py. rules[id].sql is the authored postgres/rules file ({{> includes}} intact).",
        "rules": rules,
    }
    return (json.dumps(doc, indent=1, ensure_ascii=True) + "\n").encode("utf-8")


DERIVED = [
    ("open_fdd/data/parity_contract.json", parity_contract),
    ("open_fdd/data/rule_authored_sql.json", rule_authored_sql),
]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true", help="do not write; exit 1 if any copy is stale")
    args = ap.parse_args(argv)
    stale = []
    for src_rel, dst_rel in PAIRS:
        src, dst = ROOT / src_rel, ROOT / dst_rel
        # Compare with line endings normalized: git may check the source out as CRLF and the
        # copy as LF (or the other way round) depending on the platform; content is what matters.
        data = src.read_bytes().replace(b"\r\n", b"\n")
        if dst.is_file() and dst.read_bytes().replace(b"\r\n", b"\n") == data:
            continue
        stale.append(dst_rel)
        if not args.check:
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(data)
            print(f"updated {dst_rel}")
    for dst_rel, build in DERIVED:
        data, dst = build(), ROOT / dst_rel
        if dst.is_file() and dst.read_bytes().replace(b"\r\n", b"\n") == data:
            continue
        stale.append(dst_rel)
        if not args.check:
            dst.write_bytes(data)
            print(f"updated {dst_rel}")
    if args.check and stale:
        print("stale package data (run: python scripts/nf/sync_pypi_data.py): " + ", ".join(stale), file=sys.stderr)
        return 1
    if not stale:
        print("package data is up to date")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

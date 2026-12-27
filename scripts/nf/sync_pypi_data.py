#!/usr/bin/env python3
"""Copy the role catalog data the PyPI package ships into ``open_fdd/data/``.

A wheel has no checkout, so the files it needs are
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
    # Analytics SQL templates (#1649): byte-identical copies for wheel tests and open_fdd.analytics renderers.
    ("sql/analytics/motor_roles.json", "open_fdd/data/motor_roles.json"),
    # the notebook API (open_fdd.notebook, #1958): the rule SQL pack and the tuning defaults and units, so a notebook
    # needs no checkout
    ("sql/fdd/generated/pack-postgres.json", "open_fdd/data/pack-postgres.json"),
    ("sql/fdd/tuning_catalog.json", "open_fdd/data/tuning_catalog.json"),
    # post-rule sensor-fault correlation SELECT (open_fdd.correlation)
    ("sql/fdd/fault_correlation.sql", "open_fdd/data/fault_correlation.sql"),
    ("sql/fdd/postgres/history_align.sql", "open_fdd/data/history_align.sql"),
]
for _sql in sorted((ROOT / "sql" / "analytics").glob("*.sql")):
    PAIRS.append((f"sql/analytics/{_sql.name}", f"open_fdd/data/{_sql.name}"))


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


def analytics_fragments() -> bytes:
    """Analytics ``sql/analytics/fragments/*.sql`` bodies for template {{> include}} expansion."""
    sys.path.insert(0, str(ROOT / "sql" / "analytics"))
    import render_analytics  # noqa: WPS433

    fragments: dict[str, str] = {}
    for name in render_analytics.LOADER_FILES:
        stem = Path(name).stem
        path = render_analytics.FRAGMENTS_DIR / name
        fragments[stem] = render_analytics._fragment_sql(path).rstrip("\n") + "\n"  # noqa: SLF001
    doc = {
        "_doc": "Derived by scripts/nf/sync_pypi_data.py. Fragment bodies for open_fdd.analytics.template_expand.",
        "fragments": fragments,
    }
    return (json.dumps(doc, indent=1, ensure_ascii=True) + "\n").encode("utf-8")


def sql_fragments() -> bytes:
    """Shared ``postgres/fragments/*.sql`` bodies (no comment headers) for notebook include expansion."""
    sys.path.insert(0, str(ROOT / "sql" / "fdd"))
    import render_rule  # noqa: WPS433

    fragments: dict[str, str] = {}
    frag_dir = ROOT / "sql" / "fdd" / "postgres" / "fragments"
    for rel in render_rule.LOADER_FILES:
        if "/fragments/" not in rel:
            continue
        name = Path(rel).stem
        path = frag_dir / f"{name}.sql"
        # Byte-match sql/fdd fragment bodies (no extra trailing newline; parity with load_rule_source).
        fragments[name] = render_rule._fragment_sql(path)  # noqa: SLF001
    doc = {
        "_doc": "Derived by scripts/nf/sync_pypi_data.py. Fragment bodies for open_fdd.notebook SQL expansion.",
        "fragments": fragments,
    }
    return (json.dumps(doc, indent=1, ensure_ascii=True) + "\n").encode("utf-8")


def sensor_sweep_band_sql() -> bytes:
    """Per-sweep role-limit SQL fragments at shipped defaults (no render_rule.py path at wheel runtime)."""
    sys.path.insert(0, str(ROOT))
    sys.path.insert(0, str(ROOT / "sql" / "fdd"))
    import render_rule  # noqa: WPS433

    from open_fdd.rules.sensor_sweep_catalog import load_role_limits

    tuning = json.loads((ROOT / "sql" / "fdd" / "tuning_catalog.json").read_text(encoding="utf-8"))
    role_map = json.loads((ROOT / "sql" / "fdd" / "role_map.json").read_text(encoding="utf-8"))
    inverse = {name: role for role, name in role_map.items()}
    sweep_roles = json.loads((ROOT / "open_fdd" / "data" / "sensor_sweep_roles.json").read_text(encoding="utf-8"))
    limits = load_role_limits()
    rules: dict[str, dict[str, str]] = {}
    for rid, fkey in render_rule.FRAGMENT_KEYS.items():
        rule = next(r for r in tuning["rules"] if r["rule_id"] == rid)
        names = set(sweep_roles[rid])
        frags = render_rule._sweep_fragments(rule, limits, inverse, names)  # noqa: SLF001
        rules[rid] = {k: frags[k] for k in sorted(frags)}
    doc = {
        "_doc": "Derived by scripts/nf/sync_pypi_data.py. SV-* band/limit CASE SQL at shipped sensor limits.",
        "rules": rules,
    }
    return (json.dumps(doc, indent=1, ensure_ascii=True) + "\n").encode("utf-8")


def rule_skip_predicates() -> bytes:
    """``{{REQUIRED_ROLES_ALL_NULL}}`` and ``{{REQUIRED_ROLES_KNOWN}}`` SQL per rule (from render_rule, for the notebook algorithm view)."""
    sys.path.insert(0, str(ROOT / "sql" / "fdd"))
    import render_rule  # noqa: WPS433

    tuning = json.loads((ROOT / "sql" / "fdd" / "tuning_catalog.json").read_text(encoding="utf-8"))
    doc = {
        "_doc": "Derived by scripts/nf/sync_pypi_data.py. Required-role predicates for algorithm_sql: skip (whole window), known (one row).",
        "rules": {r["rule_id"]: render_rule._required_roles_all_null_sql(r) for r in tuning["rules"]},  # noqa: SLF001
        "known": {r["rule_id"]: render_rule._required_roles_known_sql(r) for r in tuning["rules"]},  # noqa: SLF001
    }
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
    ("open_fdd/data/analytics_fragments.json", analytics_fragments),
    ("open_fdd/data/sql_fragments.json", sql_fragments),
    ("open_fdd/data/sensor_sweep_band_sql.json", sensor_sweep_band_sql),
    ("open_fdd/data/rule_skip_predicates.json", rule_skip_predicates),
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

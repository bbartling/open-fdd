#!/usr/bin/env python3
"""Check the parity coverage manifest ``tests/parity/coverage.json`` against the repo.

One row per FDD rule id (``nf-app/static/fdd-catalog.json``) and one per ``sql/analytics/*.sql`` file. The check fails on:

* a missing or extra row;
* a null pandas twin without an exemption reason, or an exemption on a row that has a twin;
* a named test file that does not exist;
* ``postgres_lane`` true while the file is not in the standalone PostgreSQL pytest line of ``.github/workflows/parity.yml``
  (and the reverse: a file in that line that no row names is fine, a row claiming the lane without it is not);
* a ``node_leg`` that is not a ``sql_grid`` kind of ``nf-app/hooks/analytics.js`` or ``renderer-parity``;
* ``known_difference`` ids that do not match ``open_fdd/data/parity_known_differences.json`` in both directions;
* the ``NO_TWIN`` set in ``tests/parity/test_parity.py`` differing from the manifest exemptions;
* when pandas is installed, a named pandas twin that does not import.

Standard library only (the twin import check is skipped when ``open_fdd`` cannot be imported). Run from anywhere.
"""
from __future__ import annotations

import argparse
import importlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = "tests/parity/coverage.json"
ENGINES = {"sqlite", "duckdb", "postgres", "timescale", "datafusion"}
ROW_KEYS = {"pandas", "exempt", "test", "engines", "postgres_lane", "node_leg", "known_difference"}


def _read(root: Path, rel: str) -> str:
    return (root / rel).read_text(encoding="utf-8")


def sql_grid_kinds(root: Path) -> set[str]:
    m = re.search(r"\[((?:'[a-z]+',?\s*)+)\]\.includes\(kind\)", _read(root, "nf-app/hooks/analytics.js"))
    if not m:
        raise SystemExit("check_parity_coverage: cannot find the sql_grid kinds in nf-app/hooks/analytics.js")
    return set(re.findall(r"'([a-z]+)'", m.group(1)))


def postgres_lane_files(root: Path) -> set[str]:
    text = _read(root, ".github/workflows/parity.yml")
    job = text[text.index("\n  postgres:"):]
    for line in job.splitlines():
        if "-m pytest" in line:
            return set(re.findall(r"(tests/[\w/]+\.py)", line))
    raise SystemExit("check_parity_coverage: no pytest line in the postgres job of .github/workflows/parity.yml")


def no_twin_set(root: Path) -> set[str]:
    text = _read(root, "tests/parity/test_parity.py")
    m = re.search(r"^NO_TWIN[^=]*=\s*set\(\)", text, re.M)
    if m:
        return set()
    m = re.search(r"^NO_TWIN[^=]*=\s*\{([^}]*)\}", text, re.M)
    if not m:
        raise SystemExit("check_parity_coverage: NO_TWIN not found in tests/parity/test_parity.py")
    return set(re.findall(r'"([A-Z0-9-]+)"', m.group(1)))


def _twin_importable(spec: str) -> str | None:
    """None when the twin resolves (or open_fdd cannot be imported here); else a reason."""
    mod, _, name = spec.partition(":")
    try:
        m = importlib.import_module(mod)
    except ImportError:
        return None
    if mod == "open_fdd.rules":
        key = re.fullmatch(r"RULES_BY_ID\[([A-Za-z0-9-]+)\]", name)
        if not key:
            return f"twin {spec!r} must look like open_fdd.rules:RULES_BY_ID[<id>]"
        return None if key.group(1) in m.RULES_BY_ID else f"twin {spec!r}: {key.group(1)} is not in RULES_BY_ID"
    return None if callable(getattr(m, name, None)) else f"twin {spec!r}: {mod} has no callable {name}"


def check(manifest: dict, root: Path = ROOT) -> list[str]:
    errs: list[str] = []
    catalog = {r["id"] for r in json.loads(_read(root, "nf-app/static/fdd-catalog.json"))["rules"]}
    analytics = {p.stem for p in (root / "sql" / "analytics").glob("*.sql")}
    kinds = sql_grid_kinds(root)
    lane = postgres_lane_files(root)
    known = {d["rule"] for d in json.loads(_read(root, "open_fdd/data/parity_known_differences.json"))["differences"]}

    for section, want in (("rules", catalog), ("analytics", analytics)):
        have = set(manifest.get(section, {}))
        for x in sorted(want - have):
            errs.append(f"{section}: missing row {x}")
        for x in sorted(have - want):
            errs.append(f"{section}: extra row {x} (not in the {'catalog' if section == 'rules' else 'sql/analytics glob'})")

    exempt_rules: set[str] = set()
    claimed_known: set[str] = set()
    for section in ("rules", "analytics"):
        for key, row in sorted(manifest.get(section, {}).items()):
            where = f"{section}.{key}"
            missing = ROW_KEYS - set(row)
            if missing:
                errs.append(f"{where}: missing fields {sorted(missing)}")
                continue
            if row["pandas"] is None:
                if not row["exempt"]:
                    errs.append(f"{where}: null pandas twin without an exemption reason")
                if section == "rules":
                    exempt_rules.add(key)
            else:
                if row["exempt"]:
                    errs.append(f"{where}: has a pandas twin and an exemption")
                if not row["test"]:
                    errs.append(f"{where}: pandas twin but no pandas == SQL test")
                why = _twin_importable(row["pandas"])
                if why:
                    errs.append(f"{where}: {why}")
            for rel in [row["test"], row.get("postgres_test"), *row.get("other_tests", [])]:
                if rel and not (root / rel).is_file():
                    errs.append(f"{where}: test file {rel} does not exist")
            bad = set(row["engines"]) - ENGINES
            if bad:
                errs.append(f"{where}: unknown engines {sorted(bad)}")
            pg_file = row.get("postgres_test") or row["test"]
            if row["postgres_lane"]:
                if "postgres" not in row["engines"]:
                    errs.append(f"{where}: postgres_lane true but postgres is not in engines")
                if pg_file not in lane:
                    errs.append(f"{where}: postgres_lane true but {pg_file} is not in the postgres pytest line of parity.yml")
            elif "postgres" in row["engines"]:
                errs.append(f"{where}: postgres in engines but postgres_lane is false")
            node = row["node_leg"]
            if node is not None and node != "renderer-parity" and node not in kinds:
                errs.append(f"{where}: node_leg {node!r} is not a sql_grid kind ({sorted(kinds)}) or renderer-parity")
            kd = row["known_difference"]
            if kd is not None:
                claimed_known.add(kd)
                if section != "rules" or kd != key:
                    errs.append(f"{where}: known_difference must be the rule's own id on a rule row, got {kd!r}")
    for x in sorted(claimed_known - known):
        errs.append(f"known_difference {x} is not in open_fdd/data/parity_known_differences.json")
    for x in sorted(known - claimed_known):
        errs.append(f"parity_known_differences.json has {x} but the manifest does not mark it")
    nt = no_twin_set(root)
    if nt != exempt_rules:
        errs.append(f"NO_TWIN in test_parity.py {sorted(nt)} != manifest exemptions {sorted(exempt_rules)}")
    return errs


def counts(manifest: dict) -> str:
    r, a = manifest["rules"], manifest["analytics"]
    return (f"rules {len(r)} (pandas twin {sum(1 for v in r.values() if v['pandas'])}, "
            f"sparql_client {sum(1 for v in r.values() if v['sparql_client'])}, "
            f"known differences {sum(1 for v in r.values() if v['known_difference'])}); "
            f"analytics {len(a)} (postgres lane {sum(1 for v in a.values() if v['postgres_lane'])}, "
            f"node leg {sum(1 for v in a.values() if v['node_leg'])})")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", type=Path, default=ROOT)
    args = ap.parse_args(argv)
    sys.path.insert(0, str(args.root))  # the twins are checked against this tree, not an installed copy
    manifest = json.loads(_read(args.root, MANIFEST))
    errs = check(manifest, args.root)
    if errs:
        print("parity coverage manifest is out of date:", file=sys.stderr)
        for e in errs:
            print(f"  - {e}", file=sys.stderr)
        return 1
    print("parity coverage OK:", counts(manifest))
    return 0


if __name__ == "__main__":
    sys.exit(main())

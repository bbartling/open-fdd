#!/usr/bin/env python3
"""Build the Open-FDD rule catalog (sql/fdd/generated/fdd-catalog.json, copied to nf-app/static/fdd-catalog.json).

Core tools read the sql/fdd/generated copy; the NF app ships the byte-identical nf-app copy.

Inputs (all in git, no NF needed):
  sql/fdd/registry.yaml            rules: id, required/optional roles, equipment kinds, parameters
  sql/fdd/role_map.json            role -> Haystack-style name (discharge_air_temperature -> discharge-air-temp)
  roles/openfdd-roles.json         role -> haystack binding (classes, markers, forbid, equip_markers, ...)
  sql/fdd/equipment_kinds.json     rule equipment kind -> Haystack equip markers
  sql/fdd/input_contract.json     role scales and typed scratch relations

For every role it records the NF classes that fill it and a Haystack marker set used when a
point has no class. The app (static/fdd.js) and the FDD hook match points with exactly this file.

    python3 scripts/nf/build_rule_catalog.py           # write the catalog
    python3 scripts/nf/build_rule_catalog.py --check   # exit 1 if it is out of date (CI)
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "sql/fdd/generated/fdd-catalog.json"
#: Byte-identical copies shipped by the NF app (the plugin reads its own tree).
COPIES = (ROOT / "nf-app/static/fdd-catalog.json",)
sys.path.insert(0, str(ROOT / "scripts/nf"))
from input_contract import load_source  # noqa: E402


#: Binding fields copied from a role's `haystack` section in roles/openfdd-roles.json.
BINDING_KEYS = ("classes", "markers", "alt_markers", "custom_markers", "forbid", "equip_markers", "equip_forbid",
                "binding_scope", "optional")

#: Mapped roles that legitimately have no point binding: operating_status is resolved from sql/fdd/run_proof.json, and
#: zone_satisfied_fraction (PERCENT 0-100) is computed per site by the FDD hook (sql/analytics/zone_satisfied_fraction.sql), not read from a point.
UNBOUND_ROLES = frozenset({"operating_status", "zone_satisfied_fraction"})


def build() -> dict:
    role_map = json.loads((ROOT / "sql/fdd/role_map.json").read_text(encoding="utf-8"))
    sweep_roles = json.loads((ROOT / "open_fdd/data/sensor_sweep_roles.json").read_text(encoding="utf-8"))
    sql_role_by_name = {name: role for role, name in role_map.items()}
    unknown_sweep_roles = sorted({name for names in sweep_roles.values() for name in names} - set(sql_role_by_name))
    if unknown_sweep_roles:
        raise SystemExit(f"sensor_sweep_roles.json contains roles absent from sql/fdd/role_map.json: {unknown_sweep_roles}")
    sensor_sweep_roles = {
        rule_id: [sql_role_by_name[name] for name in names]
        for rule_id, names in sweep_roles.items()
    }
    roles_doc = json.loads((ROOT / "roles/openfdd-roles.json").read_text(encoding="utf-8"))
    contract_roles = {r["role"]: r.get("haystack") for r in roles_doc["roles"]}
    equip_marker_implies = (roles_doc.get("haystack") or {}).get("equip_marker_implies") or {}
    kinds = json.loads((ROOT / "sql/fdd/equipment_kinds.json").read_text(encoding="utf-8"))
    kinds.pop("_doc", None)
    registry = yaml.safe_load((ROOT / "sql/fdd/registry.yaml").read_text(encoding="utf-8"))
    operating_status = json.loads((ROOT / "sql/fdd/run_proof.json").read_text(encoding="utf-8"))
    operating_status.pop("_doc", None)
    bad_proof = sorted({x for g in operating_status["own"].values() for x in g} - set(role_map))
    if bad_proof:
        raise SystemExit(f"sql/fdd/run_proof.json names roles absent from role_map.json: {bad_proof}")

    no_binding = sorted(set(role_map) - set(contract_roles))
    if no_binding:
        raise SystemExit(f"roles/openfdd-roles.json lacks roles named in sql/fdd/role_map.json: {no_binding}")
    unbound = sorted(r for r in role_map if r not in UNBOUND_ROLES
                     and not (contract_roles[r] or {}).get("explicit_only")
                     and not ((contract_roles[r] or {}).get("markers") or (contract_roles[r] or {}).get("classes")))
    if unbound:
        raise SystemExit(f"roles/openfdd-roles.json gives these mapped roles no haystack markers or classes, so no point "
                         f"could ever bind and their rules would never run: {unbound}")

    scales = {role: spec["scale"] for role, spec in load_source()["roles"].items()}
    roles = {}
    for role, name in sorted(role_map.items()):
        hay = contract_roles[role] or {}
        # An empty forbid list means "no forbid"; omit it as the shipped catalog always has (fdd.js treats both alike).
        roles[role] = {"name": name, **{k: v for k, v in hay.items() if k in BINDING_KEYS and not (k == "forbid" and not v)}}

    no_scale = sorted(set(roles) - set(scales))
    extra = sorted(set(scales) - set(roles))
    if no_scale or extra:
        raise SystemExit(f"sql/fdd/input_contract.json must declare exactly the catalog roles: missing {no_scale}, unknown {extra}")
    for role, scale in scales.items():
        qudt = {"DEG_C", "PA", "L-PER-SEC", "PERCENT", "PERCENT_RH", "PPM", "KiloW", "KiloW-HR", "A", "NUM", "K"}
        if not (scale in ("fraction", "boolean", "enumeration", "percent_rh", "text") or scale in qudt or scale.startswith("si:")):
            raise SystemExit(f"input_contract.json: {role} has an invalid scale {scale!r}")
        roles[role]["scale"] = scale

    rules = []
    for r in registry["rules"]:
        req, opt = r.get("required_roles") or [], r.get("optional_roles") or []
        missing = sorted({x for x in req + opt if x not in roles})
        unknown_kinds = sorted(set(r.get("equipment_kinds") or []) - set(kinds))
        if unknown_kinds:
            raise SystemExit(f"rule {r['rule_id']}: equipment kinds missing from equipment_kinds.json: {unknown_kinds}")
        rules.append({
            "id": r["rule_id"],
            "description": r.get("description", ""),
            "sql_file": r.get("sql_file"),
            "priority": r.get("priority"),
            "equipment_kinds": r.get("equipment_kinds") or [],
            "required_roles": req,
            "optional_roles": opt,
            "unmapped_roles": missing,
            "confirm_seconds": r.get("confirm_seconds", 0),
            "parameters": {k: v.get("default") for k, v in (r.get("parameters") or {}).items()},
            "operating_status": r.get("operating_status", "exempt"),
            **({"run_proof_note": r["run_proof_note"]} if r.get("run_proof_note") else {}),
        })
    return {
        "_generated_by": "scripts/nf/build_rule_catalog.py",
        "source": ["sql/fdd/registry.yaml", "sql/fdd/role_map.json", "sql/fdd/input_contract.json",
                   "open_fdd/data/sensor_sweep_roles.json", "roles/openfdd-roles.json", "sql/fdd/equipment_kinds.json", "sql/fdd/run_proof.json"],
        "equipment_kinds": kinds,
        "equip_marker_implies": equip_marker_implies,
        "roles": roles,
        "sensor_sweep_roles": sensor_sweep_roles,
        "operating_status": operating_status,
        "rules": rules,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true", help="fail if the committed catalog is out of date")
    args = ap.parse_args()
    text = json.dumps(build(), indent=1, ensure_ascii=False) + "\n"
    if args.check:
        stale = [p for p in (OUT, *COPIES) if (p.read_text(encoding="utf-8") if p.exists() else "") != text]
        for p in stale:
            print(f"{p.relative_to(ROOT)} is out of date: run python3 scripts/nf/build_rule_catalog.py", file=sys.stderr)
        if stale:
            return 1
        print("fdd-catalog.json is up to date")
        return 0
    for p in (OUT, *COPIES):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8", newline="\n")
    data = json.loads(text)
    print(f"wrote {OUT.relative_to(ROOT)}: {len(data['roles'])} roles, {len(data['rules'])} rules, "
          f"{sum(1 for r in data['roles'].values() if r['classes'])} roles with NF classes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

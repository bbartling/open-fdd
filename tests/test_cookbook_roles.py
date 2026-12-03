"""Every Inputs row of the generated cookbooks names a 223P role and a QUDT unit that resolve in roles/openfdd-roles.json."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "nf"))
import docs_units  # noqa: E402

VOCAB = json.loads((ROOT / "roles" / "openfdd-roles.json").read_text(encoding="utf-8"))
ROLES = {e["role"]: e for e in VOCAB["roles"]}
CONTRACT = json.loads((ROOT / "sql" / "fdd" / "input_contract.json").read_text(encoding="utf-8"))["roles"]


def _rows(name: str):
    for line in (ROOT / "docs" / "rules" / name).read_text(encoding="utf-8").splitlines():
        if line.startswith("| `") and line.count("|") >= 10:
            cells = [c.strip() for c in line.strip("|").split("|")]
            if cells[1].startswith("`") and cells[3].startswith("`"):
                yield cells


def test_vocabulary_resolves_every_contract_role_by_name_and_legacy_key():
    c = docs_units.Contract()
    for sql_role in CONTRACT:
        role, qudt = c.vocabulary(sql_role)
        assert role in ROLES and qudt != "—", sql_role
    for entry in VOCAB["roles"]:
        for key in entry.get("legacy_keys") or []:
            assert c.vocabulary(key)[0] == entry["role"], key


def test_generated_cookbook_inputs_have_role_and_qudt():
    for name in ("sql-cookbook.md", "pandas-cookbook.md"):
        rows = list(_rows(name))
        assert len(rows) > 100, name
        for cells in rows:
            role, qudt = cells[0].strip("`"), cells[3].strip("`")
            assert role in ROLES, f"{name}: Role {cells[0]} is not in roles/openfdd-roles.json"
            assert qudt != "—", f"{name}: no QUDT for {role}"
            unit = ROLES[role].get("unit")
            assert qudt == (unit.split(":", 1)[-1] if unit else "boolean"), f"{name}: {role} shows {qudt}"

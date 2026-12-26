import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts/nf"))

from input_contract import load_contract, load_source  # noqa: E402
from build_sql_pack import parse_contract  # noqa: E402


def test_every_role_has_a_typed_history_column_and_scale():
    source = load_source()
    contract = load_contract()
    roles = source["roles"]
    history = {col["name"]: col for col in contract["history"]}
    source_history = {col["name"]: col for col in source["_normalized_tables"]["history"]}
    assert set(history) == set(roles) | {"equipment_id", "timestamp_utc"}
    for role, spec in roles.items():
        assert history[role]["type"] == spec["type"]
        assert source_history[role]["role"] == role


def test_contract_states_the_alignment_the_code_does():
    from open_fdd.parity import history_align as ha

    stated = load_source()["history_grain"]["alignment"]
    assert stated["mode"] == "asof_backward"
    assert tuple(stated["context_roles"]) == ha.CONTEXT_ROLES and tuple(stated["row_roles"]) == ha.ROW_ROLES
    assert tuple(stated["rule_held_roles"]) == ha.RULE_HELD_ROLES and stated["step_share"] == ha.STEP_SHARE
    assert (stated["max_age_seconds"], stated["weather_max_age_seconds"]) == (ha.MAX_AGE_SECONDS, ha.WEATHER_MAX_AGE_SECONDS)
    assert (stated["own_share"], stated["context_share"]) == (ha.OWN_SHARE, ha.CONTEXT_SHARE)
    defaults = json.loads((ROOT / "sql/fdd/runtime_defaults.json").read_text(encoding="utf-8"))
    assert ha.MAX_AGE_SECONDS == defaults["MAX_GAP_HOURS"] * 3600
    assert ha.WEATHER_MAX_AGE_SECONDS == defaults["WEB_CADENCE_SECONDS"] + defaults["WEB_ASOF_MARGIN_SECONDS"]


def test_contract_declares_metadata_relations_and_every_rule_relation():
    contract = load_contract()
    assert set(contract) == {
        "history", "input_point", "weather", "utility_interval", "utility_monthly", "sensor_history", "sweep_series",
    }
    # every declared relation is read by some rule, and no rule reads a relation the contract does not declare
    # (authorized_series / equipment were dropped in contract version 2: 0 of 77 rules read them)
    sql_roots = (ROOT / "sql/fdd/postgres/rules", ROOT / "sql/fdd/postgres/fragments")
    all_sql = "\n".join(
        path.read_text(encoding="utf-8")
        for root in sql_roots
        for path in sorted(root.glob("*.sql"))
    )
    for table in ("authorized_series", "equipment"):
        assert not re.search(rf"\b(from|join)\s+{table}\b", all_sql, re.I), table
    for table in contract:
        assert re.search(rf"\b(from|join)\s+{table}\b", all_sql, re.I), f"no rule reads {table}"

    sys.path.insert(0, str(ROOT / "sql" / "fdd"))
    import render_rule  # noqa: E402
    sv_sql = "\n".join(
        render_rule.load_rule_source(path.name)
        for path in sorted((ROOT / "sql/fdd/postgres/rules").glob("sv_*.sql"))
    )
    # SV-STALE (#1673) enumerates expected series from sweep_series instead of a sensor_series CTE
    assert sv_sql.count("sensor_series AS (") == 4
    assert sv_sql.count("FROM sweep_series") == 1
    assert re.search(r"\bseries_id\b", sv_sql, re.I)
    assert re.search(r"\bsensor_role\b", sv_sql, re.I)


def test_standalone_ddl_and_role_scale_compatibility_are_generated():
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts/nf/build_input_contract.py"), "--check"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr or result.stdout

    scale_view = json.loads((ROOT / "sql/fdd/role_scales.json").read_text(encoding="utf-8"))
    source = load_source()
    assert scale_view["roles"] == {r: spec["scale"] for r, spec in source["roles"].items()}


def test_pack_contract_has_no_builder_only_supplementary_inputs():
    assert parse_contract() == load_contract()

"""scripts/check_sql_portability.py: the check fails on what a target cannot express, and only on that."""
import importlib.util
from pathlib import Path

import pytest

sqlglot = pytest.importorskip("sqlglot")

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("check_sql_portability", ROOT / "scripts" / "check_sql_portability.py")
port = importlib.util.module_from_spec(spec)
spec.loader.exec_module(port)


def _pack(sql):
    return {"rules": {"R": {"sql": sql}}}


def test_a_window_on_a_not_null_key_transpiles_everywhere():
    rep = port.check(_pack("SELECT SUM(x) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc) FROM history"))
    assert rep["errors"] == []
    assert set(rep["rules"]["R"]["targets"].values()) == {"ok"}


@pytest.mark.parametrize("fn", ["ROW_NUMBER()", "SUM(x)"])
def test_a_window_on_a_nullable_value_fails(fn):
    # sqlglot alone would pass the SUM case for BigQuery (it drops NULLS LAST with a warning); the check must not
    rep = port.check(_pack(f"SELECT {fn} OVER (ORDER BY zone_air_temperature) FROM history"))
    assert rep["rules"]["R"]["nullable_order_keys"] == ["zone_air_temperature"]
    assert any("ORDER BY zone_air_temperature" in e for e in rep["errors"])


def test_an_unknown_function_fails_and_a_pack_helper_is_listed():
    rep = port.check(_pack("SELECT try_double(a), frobnicate(b) FROM history"))
    assert rep["rules"]["R"]["helpers"] == ["try_double"]
    assert rep["rules"]["R"]["unknown_functions"] == ["frobnicate"]
    assert any("frobnicate" in e for e in rep["errors"])


def test_the_shipped_pack_is_portable():
    import json
    rep = port.check(json.loads(port.PACK.read_text(encoding="utf-8")))
    assert rep["errors"] == [], rep["errors"][:5]
    assert len(rep["rules"]) == 85


def test_bool_or_fails_on_sqlite_naming_function_rule_and_target():
    # #1894: sqlglot prints BOOL_OR for SQLite without complaint (as MAX), but the engine has no such function
    rep = port.check(_pack("SELECT BOOL_OR(zone_air_temperature > 1) FROM history"))
    assert any(e.startswith("R -> sqlite: BOOL_OR()") for e in rep["errors"]), rep["errors"]
    assert any(e.startswith("R -> tsql: BOOL_OR()") for e in rep["errors"]), rep["errors"]
    assert not any("-> duckdb" in e for e in rep["errors"])


def test_max_case_replacement_passes_everywhere():
    rep = port.check(_pack("SELECT MAX(CASE WHEN zone_air_temperature > 1 THEN 1 ELSE 0 END) = 1 FROM history"))
    assert rep["errors"] == []


def test_every_survives_transpile_and_fails_on_sqlite():
    rep = port.check(_pack("SELECT EVERY(zone_air_temperature > 1) FROM history"))
    assert any(e.startswith("R -> sqlite: EVERY()") for e in rep["errors"]), rep["errors"]


def test_deny_list_reads_the_ast_not_the_text():
    rep = port.check(_pack("SELECT 'BOOL_OR(x)' AS note /* BOOL_OR(x) */ FROM history"))
    assert rep["errors"] == []


def test_a_filter_clause_is_rewritten_for_sql_server_so_it_passes():
    rep = port.check(_pack("SELECT COUNT(*) FILTER (WHERE zone_air_temperature > 1) FROM history"))
    assert rep["errors"] == []

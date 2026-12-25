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
    assert len(rep["rules"]) == 92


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
    # newer sqlglot versions print EVERY as BOOL_AND; SQLite has neither
    assert any(e.startswith(("R -> sqlite: EVERY()", "R -> sqlite: BOOL_AND()")) for e in rep["errors"]), rep["errors"]


def test_sqlite_execute_probe_catches_a_function_sqlglot_leaves():
    # Transpile is clean for SQLite; only executing the printed SQL shows GENERATE_SERIES is missing (#1896).
    rep = port.check(_pack("SELECT GENERATE_SERIES(1, 2)"))
    assert any("sqlite" in e and "GENERATE_SERIES" in e.upper() for e in rep["errors"]), rep["errors"]


def test_deny_list_reads_the_ast_not_the_text():
    rep = port.check(_pack("SELECT 'BOOL_OR(x)' AS note /* BOOL_OR(x) */ FROM history"))
    assert rep["errors"] == []


def test_a_filter_clause_is_rewritten_for_sql_server_so_it_passes():
    rep = port.check(_pack("SELECT COUNT(*) FILTER (WHERE zone_air_temperature > 1) FROM history"))
    assert rep["errors"] == []


# Join shape (#1927): an ON clause with OR, or computed over both sides, can only run as a nested loop.
_RANGE_OR = ("SELECT h.x FROM history h LEFT JOIN w ON h.timestamp_utc >= w.ref_ts "
             "AND (w.next_ref_ts IS NULL OR h.timestamp_utc < w.next_ref_ts)")
_CROSS_FN = ("SELECT h.x FROM history h LEFT JOIN w ON h.timestamp_utc >= w.ref_ts "
             "AND EXTRACT(EPOCH FROM (h.timestamp_utc - w.ref_ts)) <= 900")


@pytest.mark.parametrize("sql, word", [(_RANGE_OR, "OR"), (_CROSS_FN, "both sides")])
def test_a_nested_loop_join_shape_fails(sql, word):
    rep = port.check(_pack(sql))
    assert any("nested loop" in e and word in e for e in rep["errors"]), rep["errors"]


@pytest.mark.parametrize("on", [
    "h.timestamp_utc = w.timestamp_utc",
    "h.sensor_role IS NOT DISTINCT FROM w.sensor_role",
    "h.timestamp_utc >= w.ref_ts AND h.timestamp_utc < w.next_ref_ts",
    "h.timestamp_utc = w.timestamp_utc AND w.ref_val > 0 + 1",
])
def test_plain_comparisons_in_on_pass(on):
    rep = port.check(_pack(f"SELECT h.x FROM history h LEFT JOIN w ON {on}"))
    assert not any("nested loop" in e for e in rep["errors"]), rep["errors"]


def test_analytics_join_shape_is_checked(tmp_path):
    (tmp_path / "ok.sql").write_text("SELECT g.t FROM g JOIN s ON s.t = g.t WHERE g.site = {site_id}{window_filter}")
    (tmp_path / "bad.sql").write_text("SELECT g.t FROM g JOIN s ON s.t <= g.t AND (s.n IS NULL OR g.t < s.n)")
    errors = port.check_analytics(tmp_path)
    assert len(errors) == 1 and "bad.sql" in errors[0] and "nested loop" in errors[0]


def test_the_shipped_analytics_have_no_nested_loop_joins():
    assert port.check_analytics() == []

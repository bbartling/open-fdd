"""DataFusion SQL prepare must not rewrite EXISTS inside string literals."""
from __future__ import annotations

from open_fdd.parity.datafusion_sql import prepare_rule_sql_for_datafusion, rewrite_exists_to_count


def test_exists_inside_string_literal_is_unchanged():
    sql = "SELECT 'AHU-EXISTS(1)' AS site_id WHERE 'prefix-EXISTS (x)' = 'prefix-EXISTS (x)'"
    assert prepare_rule_sql_for_datafusion(sql) == sql


def test_exists_inside_double_quoted_identifier_is_unchanged():
    sql = 'SELECT 1 AS "EXISTS(1)" FROM t'
    assert prepare_rule_sql_for_datafusion(sql) == sql


def test_executable_exists_still_rewritten():
    sql = "SELECT 1 FROM motor m WHERE EXISTS (SELECT 1 FROM run_proof p WHERE p.id = m.id)"
    out = rewrite_exists_to_count(sql)
    assert "EXISTS" not in out
    assert "COUNT(*)" in out
    assert "(SELECT 1 FROM occupied" not in out


def test_zone_comfort_window_predicate_stays_inside_occ_cte():
    sql = """WITH occupied AS (
  SELECT 1 AS start_ms, 2 AS end_ms
),
src AS (SELECT 1 AS point_key, 'e' AS equipment_id, 'zone_air_temperature' AS role, 1000 AS t, 22.0 AS value),
occ AS (
  SELECT point_key, equipment_id, role, value
  FROM src
  WHERE EXISTS (SELECT 1 FROM occupied o WHERE src.t >= o.start_ms AND src.t < o.end_ms) AND t >= 500 AND t < 2000
)
SELECT * FROM occ"""
    out = prepare_rule_sql_for_datafusion(sql)
    assert "EXISTS (SELECT 1 FROM occupied o WHERE src.t >= o.start_ms AND src.t < o.end_ms)" in out
    assert "AND t >= 500 AND t < 2000" in out
    assert "COUNT(*) FROM occupied" not in out

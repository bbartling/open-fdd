-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- Inputs must be scoped to one tenant/site and cadence; see README.md.
-- xs_copy.sql — Copied temperature pairs move together (not flatline agreement).
WITH {{> xs_copy_pair_matches}},
inputs AS (
  SELECT equipment_id,
    CASE WHEN COUNT(m1) + COUNT(m2) + COUNT(m3) + COUNT(m4) + COUNT(m5) = 0 THEN 'no_pair' ELSE 'assessed' END AS assessment
  FROM m
  GROUP BY equipment_id
),
{{> xs_copy_run_spans}},
base AS (
  SELECT
    s.equipment_id,
    s.timestamp_utc,
    i.assessment,
    CAST(CASE
      WHEN s.m1 = 1 AND s.s1 >= {{CHANGE_MIN}} THEN 1
      WHEN s.m2 = 1 AND s.s2 >= {{CHANGE_MIN}} THEN 1
      WHEN s.m3 = 1 AND s.s3 >= {{CHANGE_MIN}} THEN 1
      WHEN s.m4 = 1 AND s.s4 >= {{CHANGE_MIN}} THEN 1
      WHEN s.m5 = 1 AND s.s5 >= {{CHANGE_MIN}} THEN 1
      ELSE 0
    END AS INT) AS raw_fault
  FROM spans s
  JOIN inputs i ON i.equipment_id = s.equipment_id
),
{{> elapsed_hold}},
{{> confirm_streak}},
{{> xs_assessed_streak_final}}
{{> xs_assessed_hours_output}}

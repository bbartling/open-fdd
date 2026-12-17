-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- Inputs must be scoped to one tenant/site and cadence; see README.md.
-- xs_clip.sql — Transmitter clipped at a round full-scale step (instrumentation finding).
WITH {{> xs_clip_fan_gated_values}},
{{> xs_clip_top_flags}},
clipped AS (
  SELECT t.equipment_id, t.assessment,
    CASE WHEN t.t1 > 0 AND t.l1 < t.t1 - 0.000001
          AND ABS(t.t1 - {{CO2_ROUND}} * ROUND(t.t1 / {{CO2_ROUND}})) <= 0.000001
          AND 100.0 * SUM(a.a1) >= {{CLIP_SHARE}} * t.c1 THEN 1 ELSE 0 END AS k1,
    CASE WHEN t.t2 > 0 AND t.l2 < t.t2 - 0.000001
          AND ABS(t.t2 - {{STATIC_ROUND}} * ROUND(t.t2 / {{STATIC_ROUND}})) <= 0.000001
          AND 100.0 * SUM(a.a2) >= {{CLIP_SHARE}} * t.c2 THEN 1 ELSE 0 END AS k2,
    CASE WHEN t.t3 > 0 AND t.l3 < t.t3 - 0.000001
          AND ABS(t.t3 - {{FLOW_ROUND}} * ROUND(t.t3 / {{FLOW_ROUND}})) <= 0.000001
          AND 100.0 * SUM(a.a3) >= {{CLIP_SHARE}} * t.c3 THEN 1 ELSE 0 END AS k3
  FROM tops t
  JOIN at_top a ON a.equipment_id = t.equipment_id
  GROUP BY t.equipment_id, t.assessment, t.t1, t.l1, t.c1, t.t2, t.l2, t.c2, t.t3, t.l3, t.c3
),
base AS (
  SELECT
    a.equipment_id,
    a.timestamp_utc,
    k.assessment,
    CAST(CASE
      WHEN k.k1 = 1 AND a.a1 = 1 THEN 1
      WHEN k.k2 = 1 AND a.a2 = 1 THEN 1
      WHEN k.k3 = 1 AND a.a3 = 1 THEN 1
      ELSE 0
    END AS INT) AS raw_fault
  FROM at_top a
  JOIN clipped k ON k.equipment_id = a.equipment_id
),
{{> elapsed_hold}},
{{> confirm_streak}},
{{> xs_assessed_streak_final}}
{{> xs_assessed_hours_output}}

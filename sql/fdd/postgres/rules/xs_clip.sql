-- XS-CLIP: CO2, static, and flow clipped at round full-scale steps.
WITH {{> xs_clip_fan_gated_values}},
{{> xs_clip_top_flags}},
{{> textbook_xs_clip_round_flags}},
base AS (
  SELECT a.equipment_id, a.timestamp_utc, k.assessment,
    CAST(CASE WHEN k.k1 = 1 AND a.a1 = 1 THEN 1 WHEN k.k2 = 1 AND a.a2 = 1 THEN 1 WHEN k.k3 = 1 AND a.a3 = 1 THEN 1 ELSE 0 END AS INT) AS raw_fault
  FROM at_top a
  JOIN clipped k ON k.equipment_id = a.equipment_id
),
{{> elapsed_hold}},
{{> confirm_streak}},
{{> xs_assessed_streak_final}}
{{> xs_assessed_hours_output}}

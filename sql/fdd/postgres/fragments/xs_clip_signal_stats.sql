-- XS-CLIP per-signal stats at each timestamp ({{> xs_clip_signal_stats}}).
{{> xs_clip_fan_gated_values}},
{{> xs_clip_top_flags}},
at_peak_counts AS (
  SELECT v.equipment_id,
    SUM(CASE WHEN v.v1 IS NOT NULL AND v.v1 >= t.t1 - 0.000001 THEN 1 ELSE 0 END) AS n_at_peak1,
    SUM(CASE WHEN v.v2 IS NOT NULL AND v.v2 >= t.t2 - 0.000001 THEN 1 ELSE 0 END) AS n_at_peak2,
    SUM(CASE WHEN v.v3 IS NOT NULL AND v.v3 >= t.t3 - 0.000001 THEN 1 ELSE 0 END) AS n_at_peak3
  FROM v
  JOIN tops t ON t.equipment_id = v.equipment_id
  GROUP BY v.equipment_id
),
signal_stats AS (
  SELECT v.equipment_id, v.timestamp_utc, t.assessment, 1 AS signal_id,
    t.t1 AS peak, t.l1 AS low_value, {{CO2_ROUND}} AS step_size, t.c1 AS n_valid, c.n_at_peak1 AS n_at_peak,
    CASE WHEN v.v1 IS NOT NULL AND v.v1 >= t.t1 - 0.000001 THEN 1 ELSE 0 END AS at_peak
  FROM v JOIN tops t ON t.equipment_id = v.equipment_id JOIN at_peak_counts c ON c.equipment_id = v.equipment_id
  UNION ALL
  SELECT v.equipment_id, v.timestamp_utc, t.assessment, 2, t.t2, t.l2, {{STATIC_ROUND}}, t.c2, c.n_at_peak2,
    CASE WHEN v.v2 IS NOT NULL AND v.v2 >= t.t2 - 0.000001 THEN 1 ELSE 0 END
  FROM v JOIN tops t ON t.equipment_id = v.equipment_id JOIN at_peak_counts c ON c.equipment_id = v.equipment_id
  UNION ALL
  SELECT v.equipment_id, v.timestamp_utc, t.assessment, 3, t.t3, t.l3, {{FLOW_ROUND}}, t.c3, c.n_at_peak3,
    CASE WHEN v.v3 IS NOT NULL AND v.v3 >= t.t3 - 0.000001 THEN 1 ELSE 0 END
  FROM v JOIN tops t ON t.equipment_id = v.equipment_id JOIN at_peak_counts c ON c.equipment_id = v.equipment_id
)

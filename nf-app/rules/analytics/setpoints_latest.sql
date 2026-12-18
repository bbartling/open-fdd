-- GENERATED COPY of sql/analytics/setpoints_latest.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
-- Latest setpoint value per point (last sample in window).
-- Placeholders become checked literals at render; portable SQL over fdd.input_sample.
-- Ties at the same timestamp keep the larger value (ORDER BY value DESC).
WITH {{> setpoints_latest_plumbing }},
ranked AS (
  SELECT point_key, equipment_id, role, t, value,
         ROW_NUMBER() OVER (PARTITION BY point_key ORDER BY t DESC, value DESC) AS rn
  FROM src WHERE 1 = 1{window_filter}
)
SELECT point_key, equipment_id, role, t, value
FROM ranked
WHERE rn = 1
ORDER BY point_key

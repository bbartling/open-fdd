-- GENERATED COPY of sql/analytics/fragments/zone_comfort_plumbing.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
occupied AS (
{occupied}
),
src AS (
  SELECT s.point_key, p.equipment_id, p.role, {ts_ms} AS t, CAST(s.value AS DOUBLE PRECISION) AS value
  FROM fdd.input_sample s
  JOIN fdd.point p ON p.site_id = s.site_id AND p.point_key = s.point_key
  WHERE s.site_id = {site_id}{point_filter} AND p.role = 'zone_air_temperature'
),
occ AS (
  SELECT point_key, equipment_id, role, value
  FROM src
  WHERE EXISTS (SELECT 1 FROM occupied o WHERE src.t >= o.start_ms AND src.t < o.end_ms){window_filter}
),
agg AS (
  SELECT point_key, equipment_id, role, COUNT(*) AS n_occ,
         SUM(CASE WHEN value >= {lo} AND value <= {hi} THEN 1 ELSE 0 END) AS n_in_band
  FROM occ
  GROUP BY point_key, equipment_id, role
)

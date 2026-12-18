-- GENERATED COPY of sql/analytics/fragments/diurnal_hourly_plumbing.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
src AS (
  SELECT s.point_key, p.equipment_id, p.role, {ts_ms} AS t, CAST(s.value AS DOUBLE PRECISION) AS value
  FROM fdd.input_sample s
  JOIN fdd.point p ON p.site_id = s.site_id AND p.point_key = s.point_key
  WHERE s.site_id = {site_id}{point_filter}{role_filter}
),
win AS (
  SELECT point_key, equipment_id, role, value,
         ((t % 86400000) + 86400000) % 86400000 AS ms_of_day
  FROM src WHERE 1 = 1{window_filter}
),
hourly AS (
  SELECT point_key, equipment_id, role, value,
         CAST((ms_of_day - ms_of_day % 3600000) / 3600000 AS INTEGER) AS hour_utc
  FROM win
)

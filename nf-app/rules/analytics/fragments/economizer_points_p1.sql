-- GENERATED COPY of sql/analytics/fragments/economizer_points_p1.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
src AS (
  SELECT r.equipment_id, r.role, s.point_key, {ts_ms} AS t, CAST(s.value AS DOUBLE PRECISION) AS value
  FROM fdd.input_sample s
  JOIN roles r ON r.point_key = s.point_key
  WHERE s.site_id = {site_id}
)

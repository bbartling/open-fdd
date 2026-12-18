-- GENERATED COPY of sql/analytics/fragments/bas_vs_web_points_p1.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
bas AS (
  SELECT p.equipment_id, {ts_ms} AS t, CAST(s.value AS DOUBLE PRECISION) AS value
  FROM fdd.input_sample s
  JOIN pairs p ON p.bas_key = s.point_key
  WHERE s.site_id = {site_id}
)

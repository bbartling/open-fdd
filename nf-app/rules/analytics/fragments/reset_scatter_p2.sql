-- GENERATED COPY of sql/analytics/fragments/reset_scatter_p2.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
xs AS (
  SELECT p.scatter_id, p.max_age_ms, {ts_ms} AS t, CAST(s.value AS DOUBLE PRECISION) AS value
  FROM fdd.input_sample s
  JOIN pairs p ON p.x_key = s.point_key
  WHERE s.site_id = {site_id}
)

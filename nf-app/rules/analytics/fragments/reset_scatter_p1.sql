-- GENERATED COPY of sql/analytics/fragments/reset_scatter_p1.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
ys AS (
  SELECT p.scatter_id, {ts_ms} AS t, CAST(s.value AS DOUBLE PRECISION) AS value
  FROM fdd.input_sample s
  JOIN pairs p ON p.y_key = s.point_key
  WHERE s.site_id = {site_id}
)

-- GENERATED COPY of sql/analytics/fragments/anomaly_series_coverage_p1.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
src AS (
  SELECT s.point_key, {ts_ms} AS t, CAST(s.value AS DOUBLE PRECISION) AS value
  FROM fdd.input_sample s
  JOIN pts ON pts.point_key = s.point_key
  WHERE s.site_id = {site_id}
)

-- GENERATED COPY of sql/analytics/fragments/zone_percentile_band_p0.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
zone_t AS (
  SELECT zone_key, ts_ms - ts_ms % {bucket_ms} AS t_ms, AVG(value) AS value
  FROM zb_sample
  WHERE value IS NOT NULL
  GROUP BY zone_key, ts_ms - ts_ms % {bucket_ms}
)

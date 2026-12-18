zone_t AS (
  SELECT zone_key, ts_ms - ts_ms % {bucket_ms} AS t_ms, AVG(value) AS value
  FROM zb_sample
  WHERE value IS NOT NULL
  GROUP BY zone_key, ts_ms - ts_ms % {bucket_ms}
)

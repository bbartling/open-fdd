-- GENERATED COPY of sql/analytics/fragments/zone_percentile_band_p2.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
idx AS (
  SELECT t_ms, value, rn, n,
         CAST(((n - 1) - (n - 1) % 10) / 10 AS INTEGER) + 1 AS lo1, ((n - 1) % 10) * 0.1 AS fr1,
         CAST(((n - 1) * 5 - ((n - 1) * 5) % 10) / 10 AS INTEGER) + 1 AS lo5, (((n - 1) * 5) % 10) * 0.1 AS fr5,
         CAST(((n - 1) * 9 - ((n - 1) * 9) % 10) / 10 AS INTEGER) + 1 AS lo9, (((n - 1) * 9) % 10) * 0.1 AS fr9
  FROM ranked
)

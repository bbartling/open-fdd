-- GENERATED COPY of sql/analytics/fragments/zone_percentile_band_p1.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
ranked AS (
  SELECT t_ms, value,
         ROW_NUMBER() OVER (PARTITION BY t_ms ORDER BY value, zone_key) AS rn,
         COUNT(*) OVER (PARTITION BY t_ms) AS n
  FROM zone_t
)

-- GENERATED COPY of sql/analytics/fragments/zone_percentile_band_p3.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
q AS (
  SELECT t_ms, MAX(n) AS n,
         MAX(fr1) AS fr1, MAX(fr5) AS fr5, MAX(fr9) AS fr9,
         MAX(CASE WHEN rn = lo1 THEN value END) AS a1, MAX(CASE WHEN rn = lo1 + 1 THEN value END) AS b1,
         MAX(CASE WHEN rn = lo5 THEN value END) AS a5, MAX(CASE WHEN rn = lo5 + 1 THEN value END) AS b5,
         MAX(CASE WHEN rn = lo9 THEN value END) AS a9, MAX(CASE WHEN rn = lo9 + 1 THEN value END) AS b9
  FROM idx
  GROUP BY t_ms
)

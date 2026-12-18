-- GENERATED COPY of sql/analytics/fragments/anomaly_zscore_trailing_window_scored.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
src AS (
  SELECT s.point_key, p.equipment_id, p.role, s.ts, CAST(s.value AS DOUBLE PRECISION) AS value
  FROM fdd.input_sample s
  JOIN fdd.point p ON p.site_id = s.site_id AND p.point_key = s.point_key
  WHERE s.site_id = {site_id}{point_filter}
),
centered AS (
  SELECT point_key, equipment_id, role, ts, value,
         value - AVG(value) OVER (PARTITION BY point_key) AS v
  FROM src
),
win AS (
  SELECT point_key, equipment_id, role, ts, value, v,
         COUNT(v) OVER w AS n,
         SUM(v) OVER w AS s1,
         SUM(v * v) OVER w AS s2,
         MIN(v) OVER w AS vmin,
         MAX(v) OVER w AS vmax
  FROM centered
  WINDOW w AS (PARTITION BY point_key ORDER BY ts ROWS BETWEEN {window_minus_1} PRECEDING AND CURRENT ROW)
),
scored AS (
  SELECT point_key, equipment_id, role, ts, value,
         v - s1 / n AS dev,
         CASE WHEN n = {window} AND vmax > vmin THEN (s2 - s1 * s1 / n) / (n - 1) END AS var
  FROM win
)

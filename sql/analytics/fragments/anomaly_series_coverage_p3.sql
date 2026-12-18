spread AS (
  SELECT w.point_key, CASE WHEN a.min_val = a.max_val THEN 0.0
                           ELSE SUM((w.value - a.avg_val) * (w.value - a.avg_val)) END AS ss
  FROM win w JOIN agg a ON a.point_key = w.point_key
  GROUP BY w.point_key, a.min_val, a.max_val
)

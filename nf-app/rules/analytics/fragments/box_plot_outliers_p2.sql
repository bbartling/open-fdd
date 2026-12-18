-- GENERATED COPY of sql/analytics/fragments/box_plot_outliers_p2.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
idx AS (
  SELECT equipment_id, role, point_key, value, rn, n,
         CAST(((n - 1) - (n - 1) % 4) / 4 AS INTEGER) + 1 AS lo1, ((n - 1) % 4) * 0.25 AS fr1,
         CAST(((n - 1) * 2 - ((n - 1) * 2) % 4) / 4 AS INTEGER) + 1 AS lo2, (((n - 1) * 2) % 4) * 0.25 AS fr2,
         CAST(((n - 1) * 3 - ((n - 1) * 3) % 4) / 4 AS INTEGER) + 1 AS lo3, (((n - 1) * 3) % 4) * 0.25 AS fr3
  FROM ranked
),
q AS (
  SELECT equipment_id, role, point_key, MAX(n) AS n, MIN(value) AS mn, MAX(value) AS mx, AVG(value) AS mean,
         MAX(fr1) AS fr1, MAX(fr2) AS fr2, MAX(fr3) AS fr3,
         MAX(CASE WHEN rn = lo1 THEN value END) AS a1, MAX(CASE WHEN rn = lo1 + 1 THEN value END) AS b1,
         MAX(CASE WHEN rn = lo2 THEN value END) AS a2, MAX(CASE WHEN rn = lo2 + 1 THEN value END) AS b2,
         MAX(CASE WHEN rn = lo3 THEN value END) AS a3, MAX(CASE WHEN rn = lo3 + 1 THEN value END) AS b3
  FROM idx
  GROUP BY equipment_id, role, point_key
  HAVING MAX(n) >= 5
),
pc AS (
  SELECT equipment_id, role, point_key, n, mn, mx, mean,
         a1 + fr1 * (COALESCE(b1, a1) - a1) AS p25,
         a2 + fr2 * (COALESCE(b2, a2) - a2) AS med,
         a3 + fr3 * (COALESCE(b3, a3) - a3) AS p75
  FROM q
),
fence AS (
  SELECT equipment_id, role, point_key, n, mn, mx, mean, p25, med, p75, p75 - p25 AS iqr,
         p25 - 1.5 * (p75 - p25) AS lo_f, p75 + 1.5 * (p75 - p25) AS hi_f
  FROM pc
),
dist AS (
  SELECT r.equipment_id, r.role, r.point_key, r.t, r.value,
         CASE WHEN r.value < f.lo_f THEN f.lo_f - r.value ELSE r.value - f.hi_f END AS dist
  FROM fence f
  JOIN ranked r ON r.equipment_id = f.equipment_id AND r.role = f.role AND r.point_key = f.point_key
  WHERE r.value < f.lo_f OR r.value > f.hi_f
)

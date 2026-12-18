ranked AS (
  SELECT equipment_id, resid,
         ROW_NUMBER() OVER (PARTITION BY equipment_id ORDER BY resid, t) AS rn,
         COUNT(*) OVER (PARTITION BY equipment_id) AS n
  FROM scored
  WHERE resid IS NOT NULL
),
med AS (
  SELECT equipment_id, AVG(resid) AS median_resid
  FROM ranked
  WHERE 2 * rn IN (n, n + 1, n + 2)
  GROUP BY equipment_id
)

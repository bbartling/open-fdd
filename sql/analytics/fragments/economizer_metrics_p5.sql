totals AS (
  SELECT equipment_id,
         SUM(on_ms) AS fan_on_ms,
         SUM(fan_on) AS n_fan_on,
         SUM(ident) AS n_identifiable,
         COUNT(resid) AS n_resid,
         AVG(ABS(resid)) AS mae_resid
  FROM scored
  GROUP BY equipment_id
)

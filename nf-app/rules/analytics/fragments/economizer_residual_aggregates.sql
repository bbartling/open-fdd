-- GENERATED COPY of sql/analytics/fragments/economizer_residual_aggregates.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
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
),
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

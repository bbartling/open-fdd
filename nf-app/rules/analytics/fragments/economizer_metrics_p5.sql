-- GENERATED COPY of sql/analytics/fragments/economizer_metrics_p5.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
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

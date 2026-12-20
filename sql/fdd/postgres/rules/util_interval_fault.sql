-- UTIL-INTERVAL: mean |BAS interval kWh − utility| exceeds UTIL_INTERVAL_MAE
WITH {{> util_bas_raw}},
{{> util_interval_joined}},
agg AS (
  SELECT
    (SELECT COUNT(*) FROM util) AS n_util,
    (SELECT COUNT(*) FROM joined) AS n_pair,
    AVG(ABS(COALESCE(bas_kwh, 0.0) - COALESCE(util_kwh, 0.0))) AS mae
  FROM joined
)
SELECT
  '__UTIL_INTERVAL__' AS equipment_id,
  CASE
    WHEN n_util = 0 OR n_pair = 0 THEN NULL::double precision
    WHEN mae > {{UTIL_INTERVAL_MAE}} THEN 720.0
    ELSE 0.0
  END AS fault_hours,
  NULL::double precision AS covered_hours,
  NULL::double precision AS fault_pct
FROM agg;

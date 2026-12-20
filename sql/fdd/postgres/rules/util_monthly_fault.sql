-- UTIL-MONTHLY: |BAS monthly − utility| / utility exceeds UTIL_PCT_ERR percent
WITH {{> util_bas_raw}},
{{> util_monthly_rollups}},
joined AS (
  SELECT u.billing_period, u.util_kwh, COALESCE(b.bas_kwh, 0.0) AS bas_kwh,
    CASE
      WHEN u.util_kwh IS NULL OR u.util_kwh <= 0 THEN 0
      WHEN ABS(COALESCE(b.bas_kwh, 0.0) - u.util_kwh) / u.util_kwh * 100.0 > {{UTIL_PCT_ERR}} THEN 1
      ELSE 0
    END AS raw_fault
  FROM util u
  LEFT JOIN bas_monthly b ON b.billing_period = u.billing_period
)
SELECT '__UTIL_MONTHLY__' AS equipment_id,
  COALESCE(CAST(SUM(raw_fault) AS DOUBLE PRECISION), 0.0) * 720.0 AS fault_hours,
  NULL::double precision AS covered_hours,
  NULL::double precision AS fault_pct
FROM joined;

-- UTIL-MONTHLY: |BAS monthly − utility| / utility exceeds UTIL_PCT_ERR percent
WITH {{> util_bas_raw}},
{{> util_monthly_rollups}},
comparable AS (
  SELECT CASE
      WHEN ABS(b.bas_kwh - u.util_kwh) / u.util_kwh * 100.0 > {{UTIL_PCT_ERR}} THEN 1
      ELSE 0
    END AS raw_fault
  FROM util u
  INNER JOIN bas_monthly b ON b.billing_period = u.billing_period
  WHERE u.util_kwh > 0 AND b.bas_kwh IS NOT NULL
)
SELECT '__UTIL_MONTHLY__' AS equipment_id,
  CAST(SUM(raw_fault) AS DOUBLE PRECISION) * 720.0 AS fault_hours,
  NULL::double precision AS covered_hours,
  NULL::double precision AS fault_pct
FROM comparable;

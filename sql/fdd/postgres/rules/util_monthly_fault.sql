-- UTIL-MONTHLY: |BAS−bill| vs UTIL_PCT_ERR%; UTIL_KWH_ZERO_TOL kWh for zero bills (consumption-only).
WITH {{> util_bas_raw}},
{{> util_monthly_rollups}},
monthly AS (
  SELECT CASE
      WHEN ABS(u.util_kwh) <= {{UTIL_KWH_ZERO_TOL}} AND ABS(b.bas_kwh) <= {{UTIL_KWH_ZERO_TOL}} THEN 0
      WHEN ABS(u.util_kwh) <= {{UTIL_KWH_ZERO_TOL}} AND ABS(b.bas_kwh) > {{UTIL_KWH_ZERO_TOL}} THEN 1
      WHEN ABS(b.bas_kwh - u.util_kwh) / CASE WHEN ABS(u.util_kwh) >= {{UTIL_KWH_ZERO_TOL}}
          THEN ABS(u.util_kwh) ELSE {{UTIL_KWH_ZERO_TOL}} END * 100.0 > {{UTIL_PCT_ERR}} THEN 1
      ELSE 0
    END AS raw_fault
  FROM util u
  INNER JOIN bas_monthly b ON b.billing_period = u.billing_period
  WHERE b.bas_kwh IS NOT NULL
),
agg AS (SELECT COUNT(*) AS n_month, COALESCE(SUM(raw_fault), 0) AS faults FROM monthly)
SELECT '__UTIL_MONTHLY__' AS equipment_id,
  CASE WHEN n_month = 0 THEN NULL::double precision ELSE CAST(faults AS DOUBLE PRECISION) * 720.0 END AS fault_hours,
  NULL::double precision AS covered_hours, NULL::double precision AS fault_pct
FROM agg;

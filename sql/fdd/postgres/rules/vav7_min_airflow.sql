-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- Inputs must be scoped to one tenant/site and cadence; see README.md.
-- vav7_min_airflow.sql — three pandas branches: under-min, fixed-high flow, high min SP.
-- The under-min branch has no airflow floor (#1912): a box starved below its minimum is the fault, as in pandas.
-- Duplicate (equipment_id, timestamp_utc) rows are collapsed first (CTE d), as the pandas reference does.
-- Rolling windows use poll-derived {{FIXED_FLOW_ROWS}} (1h sample count), matching pandas.
WITH rp AS (
  -- Run proof (#1608): the input role operating_status is resolved from the model (own status, own command, feeding equipment).
  -- With the gate on and no proof bound at all, the equipment is SKIPPED: fault_hours NULL, covered_hours 0.
  SELECT equipment_id,
    CASE WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COUNT(operating_status) = 0 THEN 1 ELSE 0 END AS no_run_proof
  FROM history
  GROUP BY equipment_id
),
d AS (
  -- One row per (equipment_id, timestamp_utc): the input contract is one row per timestamp, and the pandas reference
  -- de-duplicates (keeps the last delivered row). SQL has no delivery order, so duplicate rows collapse per column
  -- with MAX. Exact duplicate rows (a re-delivered poll, what the edge profile generates) give the same row as the
  -- reference. MAX ignores NULLs, so a NULL in one copy takes the other copy's value.
  SELECT
    equipment_id,
    timestamp_utc,
    MAX(operating_status) AS operating_status,
    MAX(discharge_air_volume_flow_rate) AS discharge_air_volume_flow_rate,
    MAX(discharge_air_volume_flow_rate_minimum) AS discharge_air_volume_flow_rate_minimum,
    MAX(supply_fan_command) AS supply_fan_command,
    MAX(supply_fan_operating_status) AS supply_fan_operating_status
  FROM history
  GROUP BY equipment_id, timestamp_utc
),
h AS (
  SELECT
    operating_status,
    equipment_id,
    timestamp_utc,
    discharge_air_volume_flow_rate,
    discharge_air_volume_flow_rate_minimum,
    supply_fan_command,
    supply_fan_operating_status,
    CASE
      WHEN supply_fan_operating_status IS NOT NULL THEN CASE WHEN supply_fan_operating_status > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
      WHEN supply_fan_command IS NOT NULL THEN CASE WHEN supply_fan_command > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
      -- No fan point (#1935): airflow above the VAV_AIRFLOW_PROOF_LPS proof is the run gate, as pandas' resolve_fan_running; no airflow is not running.
      WHEN discharge_air_volume_flow_rate IS NOT NULL AND discharge_air_volume_flow_rate > {{VAV_AIRFLOW_PROOF_LPS}} THEN 1
      ELSE 0
    END AS fan_on
  FROM d
),
rolled AS (
  SELECT
    *,
    STDDEV_SAMP(discharge_air_volume_flow_rate) OVER (
      PARTITION BY equipment_id ORDER BY timestamp_utc
      ROWS BETWEEN {{FIXED_FLOW_ROWS_PRECEDING}} PRECEDING AND CURRENT ROW
    ) AS roll_std,
    AVG(discharge_air_volume_flow_rate) OVER (
      PARTITION BY equipment_id ORDER BY timestamp_utc
      ROWS BETWEEN {{FIXED_FLOW_ROWS_PRECEDING}} PRECEDING AND CURRENT ROW
    ) AS roll_mean,
    COUNT(discharge_air_volume_flow_rate) OVER (
      PARTITION BY equipment_id ORDER BY timestamp_utc
      ROWS BETWEEN {{FIXED_FLOW_ROWS_PRECEDING}} PRECEDING AND CURRENT ROW
    ) AS roll_n
  FROM h
),
base AS (
  SELECT
    equipment_id,
    timestamp_utc,
    CAST(CASE
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
      WHEN COALESCE(fan_on, 0) = 0 THEN 0
      WHEN discharge_air_volume_flow_rate IS NULL THEN 0
      WHEN discharge_air_volume_flow_rate_minimum IS NOT NULL AND discharge_air_volume_flow_rate < discharge_air_volume_flow_rate_minimum THEN 1
      -- The two stuck-flow branches need air moving: airflow above FLOW_ON_MIN, as pandas' air_on (#1914).
      WHEN roll_n >= {{FIXED_FLOW_MIN_PERIODS}}
           AND discharge_air_volume_flow_rate > {{FLOW_ON_MIN}}
           AND roll_std < {{FIXED_FLOW_MAX_STD}}
           AND roll_mean > {{FIXED_FLOW_MIN_MEAN}} THEN 1
      WHEN discharge_air_volume_flow_rate_minimum IS NOT NULL
           AND discharge_air_volume_flow_rate > {{FLOW_ON_MIN}}
           AND roll_n >= {{FIXED_FLOW_MIN_PERIODS}}
           AND discharge_air_volume_flow_rate_minimum > {{HIGH_MIN_FLOW_SP}}
           AND roll_std < {{FIXED_FLOW_MAX_STD}} THEN 1
      ELSE 0
    END AS INT) AS raw_fault,
    -- #1631: proven-on (the run-proof gate passes) time is the fault_pct denominator (active_hours)
    CASE WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN operating_status > 0.05 THEN 1 ELSE 0 END AS proof_active
  FROM rolled
),
elapsed_hold AS (
  -- Forward sample-and-hold. A gap longer than MAX_GAP_HOURS is unknown:
  -- it is not fault time, not covered time, and it breaks confirmation.
  -- The last sample has no forward interval.
  SELECT
    stepped.*,
    CASE
      WHEN stepped.dt_seconds IS NULL
        OR stepped.dt_seconds <= 0.0
        OR stepped.dt_seconds > ({{MAX_GAP_HOURS}} * 3600.0)
      THEN 0.0
      ELSE stepped.dt_seconds
    END AS held_seconds,
    CASE
      WHEN stepped.dt_seconds > ({{MAX_GAP_HOURS}} * 3600.0) THEN 1
      ELSE 0
    END AS gap_after
  FROM (
    SELECT
      src.*,
      EXTRACT(EPOCH FROM (
        LEAD(src.timestamp_utc) OVER (
          PARTITION BY src.equipment_id ORDER BY src.timestamp_utc
        ) - src.timestamp_utc
      )) AS dt_seconds
    FROM base src
  ) stepped
),
lagged AS (
  SELECT
    *,
    CASE
      WHEN raw_fault = LAG(raw_fault) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc)
       AND COALESCE(LAG(gap_after) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc), 0) = 0
      THEN 0 ELSE 1
    END AS is_new_streak
  FROM elapsed_hold
),
grp AS (
  SELECT
    *,
    SUM(is_new_streak)
      OVER (PARTITION BY equipment_id ORDER BY timestamp_utc ROWS UNBOUNDED PRECEDING) AS streak_id
  FROM lagged
),
ranked AS (
  SELECT
    *,
    SUM(held_seconds) OVER (
      PARTITION BY equipment_id, streak_id ORDER BY timestamp_utc
      ROWS UNBOUNDED PRECEDING
    ) AS streak_elapsed
  FROM grp
),
final AS (
  SELECT
    equipment_id,
    held_seconds,
    proof_active,
    CASE WHEN raw_fault = 1 AND streak_elapsed >= {{CONFIRM_SECONDS}} THEN 1 ELSE 0 END AS confirmed
  FROM ranked
)
SELECT
  equipment_id,
  CASE WHEN (SELECT rpx.no_run_proof FROM rp rpx WHERE rpx.equipment_id = final.equipment_id) = 1 THEN NULL ELSE SUM(CASE WHEN confirmed = 1 THEN held_seconds ELSE 0.0 END) / 3600.0 END AS fault_hours,
  CASE WHEN (SELECT rpx.no_run_proof FROM rp rpx WHERE rpx.equipment_id = final.equipment_id) = 1 THEN 0.0 ELSE SUM(held_seconds) / 3600.0 END AS covered_hours,
  CASE WHEN (SELECT rpx.no_run_proof FROM rp rpx WHERE rpx.equipment_id = final.equipment_id) = 1 THEN 0.0 ELSE SUM(CASE WHEN proof_active = 1 THEN held_seconds ELSE 0.0 END) / 3600.0 END AS active_hours,
  CASE WHEN (SELECT rpx.no_run_proof FROM rp rpx WHERE rpx.equipment_id = final.equipment_id) = 1 THEN NULL ELSE COALESCE(100.0 * SUM(CASE WHEN confirmed = 1 THEN held_seconds ELSE 0.0 END) / NULLIF(SUM(CASE WHEN proof_active = 1 THEN held_seconds ELSE 0.0 END), 0.0), 0.0) END AS fault_pct
FROM final
GROUP BY equipment_id;

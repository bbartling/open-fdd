-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- Inputs must be scoped to one tenant/site and cadence; see README.md.
-- vav7_min_airflow.sql — three pandas branches: under-min, fixed-high flow, high min SP.
-- The under-min branch has no airflow floor (#1912): a box starved below its minimum is the fault, as in pandas.
-- Duplicate (equipment_id, timestamp_utc) rows are collapsed first (CTE d), as the pandas reference does.
-- Rolling windows use poll-derived {{FIXED_FLOW_ROWS}} (1h sample count), matching pandas.
WITH {{> run_proof_rp_status}},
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
{{> elapsed_hold}},
{{> confirm_streak}},
{{> skip_required}},
{{> final_confirmed_proof_active}}
{{> output_gated}}

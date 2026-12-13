-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- Inputs must be scoped to one tenant/site and cadence; see README.md.
-- fc6_oa_frac_mismatch.sql — Estimated OA fraction mismatch (GL36 fault 6)
-- |RATavg − OATavg| >= ΔTmin AND |estimated OA% − design min OA%| > εF, where
-- design min OA% = MIN_FLOW_DESIGN / total VAV airflow.
WITH {{> run_proof_rp_fan}},
-- #1631: require_run_proof = 0 switches off only the resolved run-proof gate; the rule keeps its own fan condition,
-- fan-restart holdoff and active-coverage floor (as pandas: the operational gate is not the run-proof gate).
h AS (
  SELECT
    operating_status,
    equipment_id,
    timestamp_utc,
    mixed_air_temperature, return_air_temperature, outdoor_air_intake_temperature, terminal_unit_discharge_air_total_volume_flow_rate,
    supply_fan_command AS fan,
        {{> fan_on_else_null}} AS fan_on

  FROM history
),
base AS (
  SELECT
    equipment_id,
    timestamp_utc,
    CAST(CASE
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
      WHEN COALESCE(fan_on, 0) = 0 THEN 0
      WHEN COALESCE(mode_stable, 1) = 0 THEN 0
      WHEN mixed_air_temperature IS NULL OR return_air_temperature IS NULL OR outdoor_air_intake_temperature IS NULL OR fan IS NULL THEN 0
      WHEN terminal_unit_discharge_air_total_volume_flow_rate IS NULL OR terminal_unit_discharge_air_total_volume_flow_rate <= 0.0 THEN 0
      WHEN ABS(return_air_temperature - outdoor_air_intake_temperature) < {{OAT_RAT_DELTA_MIN}} THEN 0
      WHEN ABS((mixed_air_temperature - return_air_temperature) / NULLIF(outdoor_air_intake_temperature - return_air_temperature, 0)
               - {{MIN_FLOW_DESIGN}} / NULLIF(terminal_unit_discharge_air_total_volume_flow_rate, 0)) * 100.0 > {{EPS_AIRFLOW}} THEN 1
      ELSE 0
    END AS INT) AS raw_fault,
    -- #1631: proven-on (the run-proof gate passes) time is the fault_pct denominator (active_hours)
    CASE WHEN fan_on IS NULL THEN 0 WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN operating_status > 0.05 THEN 1 ELSE 0 END AS proof_active
  FROM (
  SELECT h.*,
    CASE
      WHEN COALESCE(fan_on, 0) = 0 THEN 0
      -- Startup holdoff (#1646, pandas operational_gate.apply_startup_delay): the fan has been on for MODE_DELAY_ROWS
      -- samples in a row, this one included, and the first samples of the series count as a start.
      WHEN SUM(CASE WHEN COALESCE(fan_on, 0) = 0 THEN 1 ELSE 0 END) OVER (
        PARTITION BY equipment_id ORDER BY timestamp_utc
        ROWS BETWEEN {{MODE_DELAY_ROWS_PRECEDING}} PRECEDING AND CURRENT ROW
      ) = 0
       AND COUNT(*) OVER (
        PARTITION BY equipment_id ORDER BY timestamp_utc
        ROWS BETWEEN {{MODE_DELAY_ROWS_PRECEDING}} PRECEDING AND CURRENT ROW
      ) > {{MODE_DELAY_ROWS_PRECEDING}} THEN 1
      ELSE 0
    END AS mode_stable
  FROM h
) h
),
{{> elapsed_hold}},
{{> confirm_streak}},
{{> skip_required}},
{{> final_confirmed_proof_active}}
,
{{> output_gated_cov}}

-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- Inputs must be scoped to one tenant/site and cadence; see README.md.
-- vav4_damper_full_open.sql — sustain full-open damper then confirm (pandas vav4).
WITH {{> run_proof_rp_status}},
{{> mode_hold_asof}},
h AS (
  SELECT
    operating_status,
    history.equipment_id,
    history.timestamp_utc,
    discharge_air_volume_flow_rate,
    damper_position AS dmp,
    supply_fan_command,
    supply_fan_operating_status,
    mode_asof.mode_known,
    mode_asof.mode_on,
    {{> fan_on_vav_airflow}} AS fan_on
  FROM history
  LEFT JOIN mode_asof ON mode_asof.equipment_id = history.equipment_id AND mode_asof.timestamp_utc = history.timestamp_utc
),
cond AS (
  SELECT
    equipment_id,
    timestamp_utc,
    CAST(CASE
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
      WHEN COALESCE(fan_on, 0) = 0 THEN 0
      WHEN mode_known = 0 THEN 0
      WHEN mode_on = 0 THEN 0
      WHEN dmp IS NULL THEN 0
      WHEN COALESCE(discharge_air_volume_flow_rate, 0) > {{FLOW_ON_MIN}} AND dmp > {{FULL_OPEN_PCT}} THEN 1
      ELSE 0
    END AS INT) AS cond_fault,
    mode_known,
    CASE WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN operating_status > 0.05 THEN 1 ELSE 0 END AS proof_active
  FROM h
),
{{> elapsed_hold_mode_unknown_cond}},
{{> vav4_sustain_confirm}}
{{> output_vav4_rp_scalar}}

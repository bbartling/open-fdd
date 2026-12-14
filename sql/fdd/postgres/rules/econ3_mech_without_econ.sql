-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- Inputs must be scoped to one tenant/site and cadence; see README.md.
-- econ3_mech_without_econ.sql — Mech cooling without integrated economizer
-- Web DB+DP: equipment web weather when the unit has its own dry-bulb sample; else the site row as-of (#1952).
-- Never substitute BAS outdoor_air_intake_temperature.
WITH {{> run_proof_rp_fan}},
{{> wx_oa_asof}},
{{> wx_econ_dew_points}},
h AS (
  SELECT
    operating_status,
    h.equipment_id,
    h.timestamp_utc,
    {{> wx_same_source_air_temperature}} AS weather_service_air_temperature,
    {{> wx_same_source_air_dew_point_temperature}} AS weather_service_air_dew_point_temperature,
    h.outdoor_air_intake_damper_position_command AS oa_d,
    h.cooling_valve_position_command AS clg,
    h.supply_fan_command,
    h.supply_fan_operating_status,
    CASE
      WHEN h.supply_fan_operating_status IS NOT NULL THEN CASE WHEN h.supply_fan_operating_status > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
      WHEN h.supply_fan_command IS NOT NULL THEN CASE WHEN h.supply_fan_command > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
      ELSE NULL
    END AS fan_on
  FROM history h
  LEFT JOIN wx_oa_asof wx_oa ON wx_oa.timestamp_utc = h.timestamp_utc
  LEFT JOIN wx_web_oa_dp_points wx_dp ON wx_dp.ref_ts = wx_oa.ref_ts
),
started AS (
  -- Startup holdoff (#1646, as ECON-4 #1758 and pandas operational_gate.apply_startup_delay): a sample counts only once
  -- the fan has been on for STARTUP_DELAY_ROWS samples in a row, this one included; the first sample of the series
  -- counts as a start.
  SELECT
    *,
    CASE
      WHEN MIN(COALESCE(fan_on, 0)) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc
             ROWS BETWEEN {{STARTUP_DELAY_ROWS_PRECEDING}} PRECEDING AND CURRENT ROW) = 1
       AND COUNT(*) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc
             ROWS BETWEEN {{STARTUP_DELAY_ROWS_PRECEDING}} PRECEDING AND CURRENT ROW) > {{STARTUP_DELAY_ROWS_PRECEDING}}
      THEN 1 ELSE 0
    END AS startup_ok
  FROM h
),
base AS (
  SELECT
    equipment_id,
    timestamp_utc,
    CAST(CASE
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
      WHEN COALESCE(fan_on, 0) = 0 THEN 0
      WHEN startup_ok = 0 THEN 0
      WHEN weather_service_air_temperature IS NULL OR weather_service_air_dew_point_temperature IS NULL OR oa_d IS NULL OR clg IS NULL THEN 0
      WHEN weather_service_air_temperature >= {{ECON3_DB_MIN}} AND weather_service_air_temperature < {{ECON3_DB_MAX}} AND weather_service_air_dew_point_temperature < {{ECON3_DP_MAX}}
       AND clg > {{CLG_OPEN_MIN}} AND oa_d < {{ECON3_DAMPER_HI}} THEN 1
      ELSE 0
    END AS INT) AS raw_fault,
    -- #1631: proven-on (the run-proof gate passes) time is the fault_pct denominator (active_hours)
    CASE WHEN fan_on IS NULL THEN 0 WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN operating_status > 0.05 THEN 1 ELSE 0 END AS proof_active
  FROM started
),
{{> elapsed_hold}},
{{> confirm_streak}},
{{> skip_required}},
{{> final_confirmed_proof_active}}
{{> output_gated}}

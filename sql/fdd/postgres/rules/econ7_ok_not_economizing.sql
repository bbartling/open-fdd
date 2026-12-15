-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- Inputs must be scoped to one tenant/site and cadence; see README.md.
-- econ7_ok_not_economizing.sql — Economizer OK but not economizing
-- Web DB+DP: equipment web weather when the unit has its own dry-bulb sample; else the site row as-of (#1952).
-- Never BAS outdoor_air_intake_temperature.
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
    -- #1642: mechanical-cooling proof candidates (pandas mechanical_proof_mask; MECH-OAT-1 uses the same selection)
    CASE WHEN h.compressor_operating_status IS NULL THEN NULL WHEN h.compressor_operating_status > 0.05 THEN 1 ELSE 0 END AS c1,
    CASE WHEN h.chiller_operating_status IS NULL THEN NULL WHEN h.chiller_operating_status > 0.05 THEN 1 ELSE 0 END AS c2,
    CASE WHEN h.chiller_electric_current IS NULL THEN NULL WHEN h.chiller_electric_current > {{MECH_AMPS_MIN}} THEN 1 ELSE 0 END AS c3,
    CASE WHEN h.chiller_electric_power IS NULL THEN NULL WHEN h.chiller_electric_power > {{MECH_POWER_KW_MIN}} THEN 1 ELSE 0 END AS c4,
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
proof_pick AS (
  SELECT equipment_id,
    CASE
      WHEN MAX(c1) = 1 THEN 1 WHEN MAX(c2) = 1 THEN 2 WHEN MAX(c3) = 1 THEN 3 WHEN MAX(c4) = 1 THEN 4
      WHEN COUNT(c1) > 0 THEN 1 WHEN COUNT(c2) > 0 THEN 2 WHEN COUNT(c3) > 0 THEN 3 WHEN COUNT(c4) > 0 THEN 4
      ELSE 0
    END AS proof_kind
  FROM h
  GROUP BY equipment_id
),
demand AS (
  -- cooling demand: the cooling valve open OR the selected mechanical-cooling proof on (pandas econ7_compute)
  SELECT h.*,
    CASE
      WHEN h.clg IS NOT NULL AND h.clg > {{CLG_OPEN_MIN}} THEN 1
      WHEN pp.proof_kind = 1 AND h.c1 = 1 THEN 1
      WHEN pp.proof_kind = 2 AND h.c2 = 1 THEN 1
      WHEN pp.proof_kind = 3 AND h.c3 = 1 THEN 1
      WHEN pp.proof_kind = 4 AND h.c4 = 1 THEN 1
      ELSE 0
    END AS cooling_demand
  FROM h
  JOIN proof_pick pp ON pp.equipment_id = h.equipment_id
),
started AS (
  -- #1758 startup holdoff (pandas operational_gate.apply_startup_delay): a sample counts only once the fan has been on
  -- for STARTUP_DELAY_ROWS samples in a row, this one included; the first sample of the series counts as a start.
  SELECT
    *,
    CASE
      WHEN MIN(COALESCE(fan_on, 0)) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc
             ROWS BETWEEN {{STARTUP_DELAY_ROWS_PRECEDING}} PRECEDING AND CURRENT ROW) = 1
       AND COUNT(*) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc
             ROWS BETWEEN {{STARTUP_DELAY_ROWS_PRECEDING}} PRECEDING AND CURRENT ROW) > {{STARTUP_DELAY_ROWS_PRECEDING}}
      THEN 1 ELSE 0
    END AS startup_ok
  FROM demand
),
base AS (
  SELECT
    equipment_id,
    timestamp_utc,
    CAST(CASE
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
      WHEN COALESCE(fan_on, 0) = 0 THEN 0
      WHEN startup_ok = 0 THEN 0
      WHEN weather_service_air_temperature IS NULL OR weather_service_air_dew_point_temperature IS NULL OR oa_d IS NULL THEN 0
      WHEN weather_service_air_temperature >= {{ECON7_DB_MIN}} AND weather_service_air_temperature < {{ECON7_DB_MAX}} AND weather_service_air_dew_point_temperature < {{ECON7_DP_MAX}}
       AND cooling_demand = 1 AND oa_d < {{ECON7_DAMPER_MIN}} THEN 1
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

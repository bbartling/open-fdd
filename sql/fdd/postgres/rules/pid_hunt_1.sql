-- PID-HUNT-1: analog control-output hunting over WINDOW_HOURS (PERCENT scale).
WITH {{> run_proof_rp_fan}},
{{> mode_hold_asof}},
hb AS (
  SELECT
    history.equipment_id,
    history.timestamp_utc,
    outdoor_air_intake_damper_position_command,
    cooling_valve_position_command,
    heating_valve_position_command,
    damper_position,
    terminal_unit_heating_valve_position_command,
    damper_position_command,
    supply_fan_speed_command,
    mode_asof.mode_known,
    mode_asof.mode_on AS loop_on,
    {{> fan_on_else_null}} AS fan_on
  FROM history
  LEFT JOIN mode_asof ON mode_asof.equipment_id = history.equipment_id AND mode_asof.timestamp_utc = history.timestamp_utc
),
{{> pid_hunt_output_chain}},
base AS (
  SELECT
    po.equipment_id,
    po.timestamp_utc,
    MAX(po.raw_fault) AS raw_fault,
    MAX(po.mode_known) AS mode_known,
    CASE WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN MAX(history.operating_status) > 0.05 THEN 1 ELSE 0 END AS proof_active
  FROM per_out po
  LEFT JOIN history ON history.equipment_id = po.equipment_id AND history.timestamp_utc = po.timestamp_utc
  GROUP BY po.equipment_id, po.timestamp_utc
),
{{> textbook_pid_hunt_elapsed_hold}},
{{> confirm_streak}},
{{> final_confirmed_proof_active}}
{{> textbook_pid_hunt_hours}}

-- PID-HUNT window prep: run proof, modes, unpivot, rolling metrics ({{> pid_window_inputs}}).
{{> run_proof_rp_fan}},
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
window_inputs AS (
  SELECT
    win.equipment_id,
    win.timestamp_utc,
    win.mode_known,
    win.span,
    win.tv,
    win.reversals,
    CASE
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(history.operating_status, 0) <= 0.05 THEN 0
      WHEN COALESCE(win.fan_on, 0) = 0 THEN 0
      WHEN win.mode_known = 0 THEN 0
      WHEN win.loop_on IS NOT NULL AND win.loop_on <= 0.05 THEN 0
      WHEN win.out_pct IS NULL THEN 0
      WHEN win.n_samples < CAST(CEIL({{WINDOW_ROWS}} * {{MINIMUM_COVERAGE_PCT}} / 100.0) AS INT) THEN 0
      ELSE 1
    END AS eligible
  FROM win
  LEFT JOIN history ON history.equipment_id = win.equipment_id AND history.timestamp_utc = win.timestamp_utc
)

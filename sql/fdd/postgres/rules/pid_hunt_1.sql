-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- Inputs must be scoped to one tenant/site and cadence; see README.md.
-- pid_hunt_1.sql — Suspected control-output hunting (rolling 1h metrics)
-- Matches pandas hunting_fault_mask: TV / span / cycles / reversals over
-- WINDOW_HOURS. The detection window is still a row frame (WINDOW_ROWS).
-- Fault hours integrate eligible forward deltas and do not add a phantom
-- interval after the last sample. {{WINDOW_ROWS}} / {{WINDOW_ROWS_PRECEDING}}
-- are derived from WINDOW_HOURS + POLL_SECONDS (literal ROWS bounds).
-- Control outputs arrive as PERCENT 0-100 (the ingest converts a fraction source once). Span, deadband
-- and variation thresholds are percent points; do not scale the column again.
-- exactly here, once, because the *_PCT parameters (span, deadband, total variation) are percent points.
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
    -- #1922: the control-loop gate also needs the operating mode on, with a missing sample carried or unknown; see mode_asof.
    mode_asof.mode_known,
    mode_asof.mode_on AS loop_on,
    {{> fan_on_else_null}} AS fan_on
  FROM history
  LEFT JOIN mode_asof ON mode_asof.equipment_id = history.equipment_id AND mode_asof.timestamp_utc = history.timestamp_utc
),
{{> pid_hunt_output_chain}},
base AS (
  -- OR across outputs: a sample faults when any bound output is hunting.
  SELECT
    po.equipment_id,
    po.timestamp_utc,
    MAX(po.raw_fault) AS raw_fault,
    MAX(po.mode_known) AS mode_known,
    -- #1631: proven-on (the run-proof gate passes) time is the fault_pct denominator (active_hours)
    CASE WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN MAX(history.operating_status) > 0.05 THEN 1 ELSE 0 END AS proof_active
  FROM per_out po
  LEFT JOIN history ON history.equipment_id = po.equipment_id AND history.timestamp_utc = po.timestamp_utc
  GROUP BY po.equipment_id, po.timestamp_utc
),
elapsed_hold AS (
  -- Forward sample-and-hold. A gap longer than MAX_GAP_HOURS is unknown:
  -- it is not fault time, not covered time, and it breaks confirmation.
  -- The last sample has no forward interval.
  SELECT
    stepped.*,
    CASE
      WHEN stepped.mode_known = 0 THEN 0.0   -- #1922: an unknown operating mode is not covered time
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
{{> confirm_streak}},
{{> final_confirmed_proof_active}}
SELECT
  equipment_id,
  CASE WHEN (SELECT rpx.no_run_proof FROM rp rpx WHERE rpx.equipment_id = final.equipment_id) = 1 THEN NULL ELSE SUM(CASE WHEN confirmed = 1 THEN held_seconds ELSE 0.0 END) / 3600.0 END AS fault_hours,
  CASE WHEN (SELECT rpx.no_run_proof FROM rp rpx WHERE rpx.equipment_id = final.equipment_id) = 1 THEN 0.0 ELSE SUM(held_seconds) / 3600.0 END AS covered_hours,
  CASE WHEN (SELECT rpx.no_run_proof FROM rp rpx WHERE rpx.equipment_id = final.equipment_id) = 1 THEN 0.0 ELSE SUM(CASE WHEN proof_active = 1 THEN held_seconds ELSE 0.0 END) / 3600.0 END AS active_hours,
  CASE WHEN (SELECT rpx.no_run_proof FROM rp rpx WHERE rpx.equipment_id = final.equipment_id) = 1 THEN NULL ELSE COALESCE(100.0 * SUM(CASE WHEN confirmed = 1 THEN held_seconds ELSE 0.0 END) / NULLIF(SUM(CASE WHEN proof_active = 1 THEN held_seconds ELSE 0.0 END), 0.0), 0.0) END AS fault_pct
FROM final
GROUP BY equipment_id;

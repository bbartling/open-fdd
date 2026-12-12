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
WITH rp AS (
  -- Run proof (#1608): the input role operating_status is resolved from the model (own status, own command, feeding equipment).
  -- With the gate on and no proof bound at all, the equipment is SKIPPED: fault_hours NULL, covered_hours 0.
  -- Likewise with no supply-fan status and no supply-fan command bound at all (#1916): the fan state is unknown, never assumed on.
  SELECT equipment_id,
    CASE WHEN ({{REQUIRE_RUN_PROOF}} >= 0.5 AND COUNT(operating_status) = 0)
           OR COUNT(supply_fan_operating_status) + COUNT(supply_fan_command) = 0 THEN 1 ELSE 0 END AS no_run_proof
  FROM history
  GROUP BY equipment_id
),
rps AS (
  SELECT equipment_id, timestamp_utc, MAX(operating_status) AS operating_status
  FROM history
  GROUP BY equipment_id, timestamp_utc
),
mode_obs AS (
  -- #1922: operating_mode_status as-of window (as #1929). A missing mode sample is UNKNOWN, not off and not on: the last
  -- known mode carries forward for MODE_HOLD_SECONDS, then the sample is not assessable (no fault, not covered time).
  -- Portable: the running MAX of the timestamp where the mode is known, joined back on equality.
  SELECT equipment_id, timestamp_utc, MAX(operating_mode_status) AS mode_value
  FROM history
  WHERE operating_mode_status IS NOT NULL
  GROUP BY equipment_id, timestamp_utc
),
mode_seen AS (
  SELECT
    equipment_id,
    timestamp_utc,
    MAX(CASE WHEN operating_mode_status IS NOT NULL THEN timestamp_utc END) OVER (
      PARTITION BY equipment_id ORDER BY timestamp_utc ROWS UNBOUNDED PRECEDING
    ) AS mode_ts,
    MAX(operating_mode_status) OVER (PARTITION BY equipment_id) AS mode_any
  FROM history
),
mode_asof AS (
  -- mode_known 1 = assessable (not bound at all, or a mode sample at most MODE_HOLD_SECONDS old); mode_on is the carried mode.
  -- One row per timestamp (the aggregates fold duplicate history rows).
  SELECT
    ms.equipment_id,
    ms.timestamp_utc,
    MAX(CASE WHEN ms.mode_any IS NULL THEN 1
             WHEN ms.mode_ts IS NOT NULL AND EXTRACT(EPOCH FROM (ms.timestamp_utc - ms.mode_ts)) <= {{MODE_HOLD_SECONDS}} THEN 1
             ELSE 0 END) AS mode_known,
    MAX(CASE WHEN ms.mode_any IS NULL THEN 1
             WHEN mo.mode_value > 0.05 THEN 1
             ELSE 0 END) AS mode_on
  FROM mode_seen ms
  LEFT JOIN mode_obs mo ON mo.equipment_id = ms.equipment_id AND mo.timestamp_utc = ms.mode_ts
  GROUP BY ms.equipment_id, ms.timestamp_utc),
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
    CASE
      WHEN supply_fan_operating_status IS NOT NULL THEN CASE WHEN supply_fan_operating_status > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
      WHEN supply_fan_command IS NOT NULL THEN CASE WHEN supply_fan_command > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
      ELSE NULL
    END AS fan_on
  FROM history
  LEFT JOIN mode_asof ON mode_asof.equipment_id = history.equipment_id AND mode_asof.timestamp_utc = history.timestamp_utc
),
ho AS (
  -- One series per bound control output (#1913): each is scored on its own and the results are ORed below, as pandas does.
  -- The outputs are the analog (PERCENT-scale) command roles of the roles contract (#1954). Boolean start/stop commands (fan, pump)
  -- cannot hunt and are not outputs; pandas takes the same list (CONTROL_OUTPUT_ROLES).
  SELECT equipment_id, timestamp_utc, 1 AS out_id, outdoor_air_intake_damper_position_command AS out_pct, loop_on, mode_known, fan_on FROM hb UNION ALL
  SELECT equipment_id, timestamp_utc, 2 AS out_id, cooling_valve_position_command AS out_pct, loop_on, mode_known, fan_on FROM hb UNION ALL
  SELECT equipment_id, timestamp_utc, 3 AS out_id, heating_valve_position_command AS out_pct, loop_on, mode_known, fan_on FROM hb UNION ALL
  SELECT equipment_id, timestamp_utc, 4 AS out_id, damper_position AS out_pct, loop_on, mode_known, fan_on FROM hb UNION ALL
  SELECT equipment_id, timestamp_utc, 5 AS out_id, terminal_unit_heating_valve_position_command AS out_pct, loop_on, mode_known, fan_on FROM hb UNION ALL
  SELECT equipment_id, timestamp_utc, 6 AS out_id, damper_position_command AS out_pct, loop_on, mode_known, fan_on FROM hb UNION ALL
  SELECT equipment_id, timestamp_utc, 7 AS out_id, supply_fan_speed_command AS out_pct, loop_on, mode_known, fan_on FROM hb
),
h AS (
  SELECT
    *,
    LAG(out_pct) OVER (PARTITION BY equipment_id, out_id ORDER BY timestamp_utc) AS prev_out
  FROM ho
),
deltas AS (
  SELECT
    *,
    CASE
      WHEN prev_out IS NULL OR out_pct IS NULL THEN NULL
      WHEN ABS(out_pct - prev_out) >= {{CHANGE_DEADBAND_PCT}} THEN out_pct - prev_out
      ELSE 0.0
    END AS sig_delta
  FROM h
),
dirs AS (
  -- A move is a delta of at least the deadband. Code = row number * 2 + 1 for an up move, * 2 for a down move; flat and unknown
  -- samples carry no code (#1940).
  SELECT
    *,
    CASE
      WHEN sig_delta IS NULL OR sig_delta = 0 THEN NULL
      ELSE CAST(ROW_NUMBER() OVER (PARTITION BY equipment_id, out_id ORDER BY timestamp_utc) AS INT) * 2
           + CASE WHEN sig_delta > 0 THEN 1 ELSE 0 END
    END AS move_code
  FROM deltas
),
steps AS (
  -- A reversal is a move whose direction differs from the last earlier move: flat samples between them are skipped (up, flat,
  -- down reverses), as pandas carries the last non-zero direction. The latest earlier code is a running MAX (row numbers grow).
  SELECT
    *,
    CASE
      WHEN sig_delta IS NULL THEN 0
      ELSE ABS(sig_delta)
    END AS abs_step,
    CASE
      WHEN move_code IS NULL THEN 0
      WHEN MAX(move_code) OVER (
        PARTITION BY equipment_id, out_id ORDER BY timestamp_utc ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
      ) IS NULL THEN 0
      WHEN MOD(move_code, 2) <> MOD(MAX(move_code) OVER (
        PARTITION BY equipment_id, out_id ORDER BY timestamp_utc ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
      ), 2) THEN 1
      ELSE 0
    END AS reversal_event
  FROM dirs
),
win AS (
  SELECT
    equipment_id,
    timestamp_utc,
    out_id,
    out_pct,
    fan_on,
    loop_on,
    mode_known,
    COUNT(out_pct) OVER (
      PARTITION BY equipment_id, out_id ORDER BY timestamp_utc
      ROWS BETWEEN {{WINDOW_ROWS_PRECEDING}} PRECEDING AND CURRENT ROW
    ) AS n_samples,
    SUM(abs_step) OVER (
      PARTITION BY equipment_id, out_id ORDER BY timestamp_utc
      ROWS BETWEEN {{WINDOW_ROWS_PRECEDING}} PRECEDING AND CURRENT ROW
    ) AS tv,
    MAX(out_pct) OVER (
      PARTITION BY equipment_id, out_id ORDER BY timestamp_utc
      ROWS BETWEEN {{WINDOW_ROWS_PRECEDING}} PRECEDING AND CURRENT ROW
    )
      - MIN(out_pct) OVER (
      PARTITION BY equipment_id, out_id ORDER BY timestamp_utc
      ROWS BETWEEN {{WINDOW_ROWS_PRECEDING}} PRECEDING AND CURRENT ROW
    ) AS span,
    SUM(reversal_event) OVER (
      PARTITION BY equipment_id, out_id ORDER BY timestamp_utc
      ROWS BETWEEN {{WINDOW_ROWS_PRECEDING}} PRECEDING AND CURRENT ROW
    ) AS reversals
  FROM steps
),
per_out AS (
  SELECT
    equipment_id,
    timestamp_utc,
    CAST(CASE
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
      WHEN COALESCE(fan_on, 0) = 0 THEN 0
      WHEN mode_known = 0 THEN 0
      WHEN loop_on IS NOT NULL AND loop_on <= 0.05 THEN 0
      WHEN out_pct IS NULL THEN 0
      WHEN n_samples < CAST(CEIL({{WINDOW_ROWS}} * {{MINIMUM_COVERAGE_PCT}} / 100.0) AS INT) THEN 0
      WHEN span < {{MINIMUM_SPAN_PCT}} THEN 0
      WHEN tv < {{TOTAL_VARIATION_FAULT_PCT}} THEN 0
      WHEN span <= 0 THEN 0
      WHEN (tv / (2.0 * NULLIF(span, 0))) < {{MINIMUM_EQUIVALENT_CYCLES}} THEN 0
      WHEN reversals < {{MINIMUM_REVERSALS}} THEN 0
      ELSE 1
    END AS INT) AS raw_fault,
    mode_known
  FROM win
  LEFT JOIN rps USING (equipment_id, timestamp_utc)
),
base AS (
  -- OR across outputs: a sample faults when any bound output is hunting.
  SELECT
    po.equipment_id,
    po.timestamp_utc,
    MAX(po.raw_fault) AS raw_fault,
    MAX(po.mode_known) AS mode_known,
    -- #1631: proven-on (the run-proof gate passes) time is the fault_pct denominator (active_hours)
    CASE WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN MAX(r.operating_status) > 0.05 THEN 1 ELSE 0 END AS proof_active
  FROM per_out po
  LEFT JOIN rps r ON r.equipment_id = po.equipment_id AND r.timestamp_utc = po.timestamp_utc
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

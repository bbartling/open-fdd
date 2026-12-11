-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- Inputs must be scoped to one tenant/site and cadence; see README.md.
-- fc4_os_hunting.sql — PID hunting (operating-state oscillation), GL36 fault 4
-- ΔOS > ΔOSmax during the clock hour: count how many times the AHU *enters* each
-- operating state within the hour and flag the whole hour when any state is
-- entered more than DELTA_OS_MAX times.
-- Operating states: 1 = min OA, 2 = economizer, 3 = mechanical cooling, 4 = heating (#1907)
-- (0 = fan off, not counted).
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
-- #1631: require_run_proof = 0 switches off only the resolved run-proof gate; the rule keeps its own fan condition,
-- fan-restart holdoff and active-coverage floor (as pandas: the operational gate is not the run-proof gate).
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
h AS (
  SELECT
    history.equipment_id,
    history.timestamp_utc,
    outdoor_air_intake_damper_position_command AS oa_d,
    cooling_valve_position_command AS clg,
    heating_valve_position_command AS htg,
    -- #1922: the control-loop gate (pandas operational_gate kind control_loop) also needs the operating mode on; see mode_asof.
    mode_asof.mode_known,
    mode_asof.mode_on,
    CASE
      WHEN supply_fan_operating_status IS NOT NULL THEN CASE WHEN supply_fan_operating_status > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
      WHEN supply_fan_command IS NOT NULL THEN CASE WHEN supply_fan_command > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
      ELSE NULL
    END AS fan_on
  FROM history
  LEFT JOIN mode_asof ON mode_asof.equipment_id = history.equipment_id AND mode_asof.timestamp_utc = history.timestamp_utc
),
modes AS (
  SELECT
    h.equipment_id,
    h.timestamp_utc,
    DATE_TRUNC('hour', h.timestamp_utc) AS clock_hour,
    CASE
      WHEN COALESCE(fan_on, 0) = 0 THEN 0
      WHEN clg IS NOT NULL AND clg > 0.1 THEN 3
      WHEN oa_d IS NOT NULL AND oa_d > 0.5 THEN 2
      WHEN htg IS NOT NULL AND htg > 0 THEN 4
      ELSE 1
    END AS op_mode,
    mode_known,
    mode_on,
    CASE WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN rps.operating_status > 0.05 THEN 1 ELSE 0 END AS proven
  FROM h
  LEFT JOIN rps USING (equipment_id, timestamp_utc)
),
-- #1631: entries are counted over PROVEN samples only (the sequence skips unproven time, so a transition across
-- unproven time is not an entry and an unproven flap cannot reach the hourly count); pandas fc4 does the same.
entries AS (
  SELECT
    equipment_id,
    timestamp_utc,
    clock_hour,
    op_mode,
    CASE
      WHEN op_mode = 0 THEN 0
      WHEN LAG(op_mode) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc) IS NULL THEN 0
      WHEN op_mode <> LAG(op_mode) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc) THEN 1
      ELSE 0
    END AS is_entry
  FROM modes
  WHERE proven = 1
),
hourly_counts AS (
  SELECT
    equipment_id,
    clock_hour,
    SUM(CASE WHEN is_entry = 1 AND op_mode = 1 THEN 1 ELSE 0 END) AS entries_min_oa,
    SUM(CASE WHEN is_entry = 1 AND op_mode = 2 THEN 1 ELSE 0 END) AS entries_econ,
    SUM(CASE WHEN is_entry = 1 AND op_mode = 3 THEN 1 ELSE 0 END) AS entries_mech,
    SUM(CASE WHEN is_entry = 1 AND op_mode = 4 THEN 1 ELSE 0 END) AS entries_htg
  FROM entries
  GROUP BY equipment_id, clock_hour
),
hourly AS (
  SELECT
    m.equipment_id,
    m.timestamp_utc,
    m.mode_known,
    m.mode_on,
    COALESCE(hc.entries_min_oa, 0) AS entries_min_oa,
    COALESCE(hc.entries_econ, 0) AS entries_econ,
    COALESCE(hc.entries_mech, 0) AS entries_mech,
    COALESCE(hc.entries_htg, 0) AS entries_htg
  FROM modes m
  LEFT JOIN hourly_counts hc
    ON hc.equipment_id = m.equipment_id AND hc.clock_hour = m.clock_hour
),
base AS (
  SELECT
    equipment_id,
    timestamp_utc,
    CAST(CASE
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
      WHEN mode_known = 0 THEN 0
      WHEN mode_on = 0 THEN 0
      WHEN entries_min_oa > {{DELTA_OS_MAX}} THEN 1
      WHEN entries_econ > {{DELTA_OS_MAX}} THEN 1
      WHEN entries_mech > {{DELTA_OS_MAX}} THEN 1
      WHEN entries_htg > {{DELTA_OS_MAX}} THEN 1
      ELSE 0
    END AS INT) AS raw_fault,
    mode_known,
    -- #1631: proven-on (the run-proof gate passes) time is the fault_pct denominator (active_hours)
    CASE WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN operating_status > 0.05 THEN 1 ELSE 0 END AS proof_active
  FROM hourly
  LEFT JOIN rps USING (equipment_id, timestamp_utc)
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
, cov AS (
  SELECT equipment_id,
    100.0 * AVG(CAST(CASE WHEN COALESCE(fan_on, 0) = 1 AND mode_known = 1 AND mode_on = 1 THEN 1 ELSE 0 END AS DOUBLE PRECISION)) AS cov_pct
  FROM h
  GROUP BY equipment_id
)
SELECT
  f.equipment_id,
  CASE WHEN (SELECT rpx.no_run_proof FROM rp rpx WHERE rpx.equipment_id = f.equipment_id) = 1 THEN NULL ELSE CASE
    WHEN MAX(c.cov_pct) < {{MINIMUM_ACTIVE_COVERAGE_PCT}} THEN 0.0
    ELSE SUM(CASE WHEN f.confirmed = 1 THEN f.held_seconds ELSE 0.0 END) / 3600.0
  END END AS fault_hours,
  CASE WHEN (SELECT rpx.no_run_proof FROM rp rpx WHERE rpx.equipment_id = f.equipment_id) = 1 THEN 0.0 ELSE SUM(f.held_seconds) / 3600.0 END AS covered_hours,
  CASE WHEN (SELECT rpx.no_run_proof FROM rp rpx WHERE rpx.equipment_id = f.equipment_id) = 1 THEN 0.0 ELSE SUM(CASE WHEN f.proof_active = 1 THEN f.held_seconds ELSE 0.0 END) / 3600.0 END AS active_hours,
  CASE WHEN (SELECT rpx.no_run_proof FROM rp rpx WHERE rpx.equipment_id = f.equipment_id) = 1 THEN NULL ELSE CASE
    WHEN MAX(c.cov_pct) < {{MINIMUM_ACTIVE_COVERAGE_PCT}} THEN 0.0
    ELSE COALESCE(100.0 * SUM(CASE WHEN f.confirmed = 1 THEN f.held_seconds ELSE 0.0 END) / NULLIF(SUM(CASE WHEN f.proof_active = 1 THEN f.held_seconds ELSE 0.0 END), 0.0), 0.0)
  END END AS fault_pct
FROM final f
LEFT JOIN cov c ON f.equipment_id = c.equipment_id
GROUP BY f.equipment_id;

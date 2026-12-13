-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- Inputs must be scoped to one tenant/site and cadence; see README.md.
-- econ4_low_oa_frac.sql — ECON-4 low estimated OA fraction + confirm (600s)
-- #2008 Option A: a required temperature NULL on every row of the equipment is the run-proof skip shape.
-- Outdoor air is the effective value: the BAS role when any sample is bound, else web weather.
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
{{> wx_oa_asof}},
h AS (
  SELECT
    h.operating_status,
    h.equipment_id,
    h.timestamp_utc,
    h.mixed_air_temperature,
    h.return_air_temperature,
    {{> effective_oa}} AS outdoor_air_intake_temperature,
    h.outdoor_air_intake_damper_position_command,
    -- #1999: the per-sample fault threshold (PERCENT). A bound AHU minimum (0-100) less the margin, floored at 0; a bound 0 means
    -- no minimum, so nothing is assessed; unbound, NULL or out of 0-100 falls back to the rule default for that sample.
    CASE
      WHEN h.outdoor_air_intake_minimum IS NULL OR h.outdoor_air_intake_minimum < 0 OR h.outdoor_air_intake_minimum > 100 THEN {{OA_MIN_PCT}}
      WHEN h.outdoor_air_intake_minimum = 0 THEN NULL
      WHEN h.outdoor_air_intake_minimum - {{OA_MIN_MARGIN_PCT}} > 0 THEN h.outdoor_air_intake_minimum - {{OA_MIN_MARGIN_PCT}}
      ELSE 0.0
    END AS oa_thr,
    -- #1999: a bound design OA fraction (in 0-100, not the "0 = no minimum" case) always drives assessment. Otherwise a damper
    -- command below min_oa_damper_pct is intentional min-OA mode and is not assessed (damper stroke is not OA fraction).
    CASE
      WHEN h.outdoor_air_intake_minimum IS NOT NULL AND h.outdoor_air_intake_minimum > 0 AND h.outdoor_air_intake_minimum <= 100 THEN 1
      WHEN h.outdoor_air_intake_damper_position_command IS NOT NULL
       AND h.outdoor_air_intake_damper_position_command < {{MIN_OA_DAMPER_PCT}} THEN 0
      ELSE 1
    END AS oa_mode_ok,
    CASE
      WHEN h.supply_fan_operating_status IS NOT NULL THEN CASE WHEN h.supply_fan_operating_status > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
      WHEN h.supply_fan_command IS NOT NULL THEN CASE WHEN h.supply_fan_command > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
      ELSE NULL
    END AS fan_on

  FROM history h
  LEFT JOIN wx_oa_asof wx_oa ON wx_oa.timestamp_utc = h.timestamp_utc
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
      WHEN oa_mode_ok = 0 THEN 0
      -- #1642: fan = status when bound, else command (fan_on above), as pandas _fan
      WHEN fan_on = 1 AND mixed_air_temperature IS NOT NULL AND return_air_temperature IS NOT NULL AND outdoor_air_intake_temperature IS NOT NULL
       AND ABS(return_air_temperature - outdoor_air_intake_temperature) > {{OAT_RAT_DELTA_MIN}}
       AND ((mixed_air_temperature - return_air_temperature) / NULLIF(outdoor_air_intake_temperature - return_air_temperature, 0)) * 100.0 < oa_thr
      THEN 1 ELSE 0 END AS INT) AS raw_fault,
    -- #1631: proven-on (the run-proof gate passes) time is the fault_pct denominator (active_hours)
    CASE WHEN fan_on IS NULL THEN 0 WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN operating_status > 0.05 THEN 1 ELSE 0 END AS proof_active
  FROM started
),
{{> elapsed_hold}},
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
{{> skip_required}},
final AS (
  SELECT
    equipment_id,
    held_seconds,
    proof_active,
    CASE WHEN raw_fault = 1 AND streak_elapsed >= {{CONFIRM_SECONDS}} THEN 1 ELSE 0 END AS confirmed
  FROM ranked
)
{{> output_gated}}

-- PID hunt: unpivot control outputs through per-output fault test ({{> pid_hunt_output_chain}}).
-- Requires hb CTE and history for per_out join.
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
  LEFT JOIN history USING (equipment_id, timestamp_utc)
)

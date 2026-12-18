-- PID-HUNT-1: control-output hunting over WINDOW_HOURS (PERCENT-scale outputs).
WITH {{> pid_window_inputs}},
per_out AS (
  SELECT equipment_id, timestamp_utc, mode_known,
    CAST(CASE
      WHEN eligible = 0 THEN 0
      WHEN span < {{MINIMUM_SPAN_PCT}} OR span <= 0 THEN 0
      WHEN tv < {{TOTAL_VARIATION_FAULT_PCT}} THEN 0
      WHEN (tv / (2.0 * NULLIF(span, 0))) < {{MINIMUM_EQUIVALENT_CYCLES}} THEN 0
      WHEN reversals < {{MINIMUM_REVERSALS}} THEN 0
      ELSE 1
    END AS INT) AS raw_fault
  FROM window_inputs
),
{{> pid_any_output_by_time}},
{{> textbook_pid_hunt_elapsed_hold}},
{{> confirm_streak}},
{{> final_confirmed_proof_active}}
{{> textbook_pid_hunt_hours}}

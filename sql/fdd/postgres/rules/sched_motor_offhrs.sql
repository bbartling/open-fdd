-- SCHED-MOTOR-OFFHRS: motor on while unoccupied and zones satisfied
WITH {{> textbook_sched_motor_base}},
rated AS (
  SELECT
    equipment_id,
    timestamp_utc,
    CAST(CASE WHEN on_bit IS NULL OR unocc IS NULL OR zone_satisfied_fraction IS NULL THEN 0 ELSE 1 END AS INT) AS assessed,
    CAST(CASE
      WHEN on_bit IS NULL OR unocc IS NULL OR zone_satisfied_fraction IS NULL THEN 0
      WHEN on_bit = 1 AND unocc = 1 AND zone_satisfied_fraction >= 100.0 * {{ZONE_SAT_FRACTION}} - 1e-9 THEN 1
      ELSE 0
    END AS INT) AS raw_fault
  FROM base
),
{{> elapsed_hold_rated}},
{{> confirm_streak}},
{{> textbook_sched_motor_confirm}}

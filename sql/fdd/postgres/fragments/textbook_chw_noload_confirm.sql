-- Confirm streak and final row for CHW-NOLOAD-1 ({{> textbook_chw_noload_confirm}}).
{{> elapsed_hold}},
{{> confirm_streak}},
final AS (
  SELECT
    equipment_id,
    held_seconds,
    sat_present,
    CASE WHEN raw_fault = 1 AND streak_elapsed >= {{CONFIRM_SECONDS}} THEN 1 ELSE 0 END AS confirmed
  FROM ranked
)

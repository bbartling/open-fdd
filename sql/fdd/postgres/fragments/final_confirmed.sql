-- final CTE for screening / simple-output rules: confirmed from ranked.
-- Timeline parser reads held_seconds + confirmed (adds timestamp_utc when missing).
-- #2008 Option A hooks the equipment-level skip into output_simple via skip_required (not here).
final AS (
  SELECT
    equipment_id,
    held_seconds,
    CASE WHEN raw_fault = 1 AND streak_elapsed >= {{CONFIRM_SECONDS}} THEN 1 ELSE 0 END AS confirmed
  FROM ranked
)

-- XS assessed rules: confirmed flag after {{> confirm_streak}} (requires assessment column on ranked).
final AS (
  SELECT
    equipment_id,
    held_seconds,
    assessment,
    CASE WHEN raw_fault = 1 AND streak_elapsed >= {{CONFIRM_SECONDS}} THEN 1 ELSE 0 END AS confirmed
  FROM ranked
)

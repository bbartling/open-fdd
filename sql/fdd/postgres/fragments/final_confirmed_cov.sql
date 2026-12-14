-- final CTE when covered_hours counts only cov_known samples (ADR-015).
final AS (
  SELECT
    equipment_id,
    held_seconds,
    cov_known,
    CASE WHEN raw_fault = 1 AND streak_elapsed >= {{CONFIRM_SECONDS}} THEN 1 ELSE 0 END AS confirmed
  FROM ranked
)

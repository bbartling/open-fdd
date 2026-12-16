-- final CTE for run-proof / active_hours rules: confirmed + proof_active from ranked.
-- Feeds output_gated_cov. Timeline parser adds timestamp_utc when missing.
final AS (
  SELECT
    equipment_id,
    held_seconds,
    proof_active,
    CASE WHEN raw_fault = 1 AND streak_elapsed >= {{CONFIRM_SECONDS}} THEN 1 ELSE 0 END AS confirmed
  FROM ranked
)

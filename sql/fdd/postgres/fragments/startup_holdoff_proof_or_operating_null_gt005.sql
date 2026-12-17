-- Plant startup holdoff: proof_on else NULL/high operating_status on prior h CTE ({{> startup_holdoff_proof_or_operating_null_gt005}}).
started AS (
  SELECT
    *,
    CASE
      WHEN MIN(COALESCE(proof_on, CASE WHEN operating_status IS NULL OR operating_status > 0.05 THEN 1 ELSE 0 END))
             OVER (PARTITION BY equipment_id ORDER BY timestamp_utc
             ROWS BETWEEN {{STARTUP_DELAY_ROWS_PRECEDING}} PRECEDING AND CURRENT ROW) = 1
       AND COUNT(*) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc
             ROWS BETWEEN {{STARTUP_DELAY_ROWS_PRECEDING}} PRECEDING AND CURRENT ROW) > {{STARTUP_DELAY_ROWS_PRECEDING}}
      THEN 1 ELSE 0
    END AS startup_ok
  FROM h
)

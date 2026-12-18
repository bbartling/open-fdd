-- XS-CLIP: CO2, static, and flow clipped at round full-scale steps.
WITH {{> xs_clip_signal_stats}},
base AS (
  SELECT equipment_id, timestamp_utc, assessment,
    CAST(MAX(CASE
      WHEN at_peak = 1 AND peak > 0 AND low_value < peak - 0.000001
        AND ABS(peak - step_size * ROUND(peak / step_size)) <= 0.000001
        AND 100.0 * n_at_peak >= {{CLIP_SHARE}} * n_valid
      THEN 1 ELSE 0 END) AS INT) AS raw_fault
  FROM signal_stats
  GROUP BY equipment_id, timestamp_utc, assessment
),
{{> elapsed_hold}},
{{> confirm_streak}},
{{> xs_assessed_streak_final}}
{{> xs_assessed_hours_output}}

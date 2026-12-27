-- OA-1: Low outdoor-air fraction
WITH {{> textbook_oa1_operating}},
base AS (
  SELECT equipment_id, timestamp_utc,
    CAST(CASE
      WHEN eligible = 1 AND fan_on = 1
       AND ABS(rat - oat) > {{OAT_RAT_GUARD}}
       AND 100.0 * (mat - rat) / NULLIF(oat - rat, 0) < oa_thr THEN 1
      WHEN fan_on = 1 AND oat IS NULL THEN NULL
      ELSE 0 END AS INT) AS raw_fault,
    {{> textbook_proof_active_fan}}
  FROM row_ready
),
{{> elapsed_hold}},
{{> confirm_streak}},
{{> skip_required}},
{{> final_confirmed_proof_active}}
{{> output_gated}}

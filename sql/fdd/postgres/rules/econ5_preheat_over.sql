-- ECON-5: Preheat discharge above outdoor-air or SAT target
WITH {{> textbook_econ5_operating}},
base AS (
  SELECT equipment_id, timestamp_utc,
    CAST(CASE
      WHEN sat_sp IS NULL THEN NULL
      WHEN eligible = 1 AND htg > {{HTG_OPEN_MIN}}
       AND ((oat > sat_sp AND preheat - oat > {{PREHEAT_OVER}})
         OR (oat < sat_sp AND preheat - sat_sp > {{PREHEAT_OVER}}))
      THEN 1 ELSE 0 END AS INT) AS raw_fault,
    proof_active
  FROM row_ready
),
{{> elapsed_hold}},
{{> confirm_streak}},
{{> skip_required}},
{{> final_confirmed_proof_active}}
{{> output_gated}}

-- Operating chain for pilot rule (textbook_chw1_operating).
rp AS (
  SELECT equipment_id,
    CASE WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COUNT(operating_status) = 0 THEN 1 ELSE 0 END AS no_run_proof
  FROM history
  GROUP BY equipment_id
),
{{> plant_chw_proof_h}},
{{> plant_proof_on_chw}},
{{> plant_startup_holdoff_proof}}

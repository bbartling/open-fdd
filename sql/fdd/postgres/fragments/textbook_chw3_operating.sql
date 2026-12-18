-- Operating chain for CHW-3 with startup holdoff ({{> textbook_chw3_operating}}).
rp AS (
  SELECT equipment_id,
    CASE WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COUNT(operating_status) = 0 THEN 1 ELSE 0 END AS no_run_proof
  FROM history
  GROUP BY equipment_id
),
{{> plant_chw_supply_h}},
{{> plant_proof_on_hydronic}},
{{> plant_startup_holdoff_proof}}

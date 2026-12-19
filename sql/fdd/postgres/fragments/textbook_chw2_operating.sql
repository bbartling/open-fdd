-- Operating chain for CHW-2 ({{> textbook_chw2_operating}}).
rp AS (
  SELECT equipment_id,
    CASE WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COUNT(operating_status) = 0 THEN 1 ELSE 0 END AS no_run_proof
  FROM history
  GROUP BY equipment_id
),
{{> plant_chw_hydronic_h}},
{{> plant_proof_on_hydronic}}

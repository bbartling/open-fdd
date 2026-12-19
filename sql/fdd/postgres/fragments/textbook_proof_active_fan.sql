-- Active-hours denominator when supply-fan proof is available ({{> textbook_proof_active_fan}}).
CASE WHEN fan_on IS NULL THEN 0 WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN operating_status > 0.05 THEN 1 ELSE 0 END AS proof_active

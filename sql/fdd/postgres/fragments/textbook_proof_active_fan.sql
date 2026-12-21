-- Active-hours denominator when supply-fan proof is available ({{> textbook_proof_active_fan}}).
-- #2123/#2124: proven-off fan_on=0 never counts active; unknown fan_on IS NULL does not assess.
CASE WHEN fan_on = 0 OR fan_on IS NULL THEN 0
     WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
     ELSE 1 END AS proof_active

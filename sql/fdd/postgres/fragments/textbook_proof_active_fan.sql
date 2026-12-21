-- Active-hours denominator when supply-fan proof is available ({{> textbook_proof_active_fan}}).
-- #2123/#2124: fan_on is authoritative; disabling equipment run-proof must not count a known-off fan as active.
CASE WHEN fan_on IS NULL OR COALESCE(fan_on, 0) = 0 THEN 0
     WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
     ELSE 1 END AS proof_active

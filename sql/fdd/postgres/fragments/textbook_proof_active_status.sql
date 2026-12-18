-- Active-hours denominator from operating_status only ({{> textbook_proof_active_status}}).
CASE WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN operating_status > 0.05 THEN 1 ELSE 0 END AS proof_active

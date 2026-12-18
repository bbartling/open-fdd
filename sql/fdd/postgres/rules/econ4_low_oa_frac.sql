-- ECON-4: Low estimated outdoor-air fraction
-- Fault: mixed-air OA fraction below threshold when fan is on and OA mode allows assessment.
-- Uses effective OAT (BAS when bound, else web weather).
WITH {{> run_proof_rp_fan}},
{{> wx_oa_asof}},
{{> econ4_oa_h}},
{{> textbook_startup_fan}},
{{> econ4_fault_base}},
{{> elapsed_hold}},
{{> confirm_streak}},
{{> skip_required}},
{{> final_confirmed_proof_active}}
{{> output_gated}}

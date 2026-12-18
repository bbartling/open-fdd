-- OA-1: Low outdoor-air fraction (site ventilation)
-- Fault: OA fraction below threshold (same mixed-air estimate as ECON-4, site defaults).
-- Guard skips samples where return and outdoor air are within OAT_RAT_GUARD.
WITH {{> run_proof_rp_fan}},
{{> wx_oa_asof}},
{{> oa1_oa_h}},
{{> textbook_startup_fan}},
{{> oa1_fault_base}},
{{> elapsed_hold}},
{{> confirm_streak}},
{{> skip_required}},
{{> final_confirmed_proof_active}}
{{> output_gated}}

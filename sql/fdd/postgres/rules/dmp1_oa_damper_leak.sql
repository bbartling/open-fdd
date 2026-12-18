-- DMP-1: Outdoor-air damper leakage at commanded closed
-- LEAK_DELTA is an absolute temperature difference in °C between mixed and outdoor air.
-- Fault: damper commanded closed but mixed air tracks outdoor air within LEAK_DELTA.
-- Damper command fraction ≤ 5 % is treated as commanded closed.
-- Confirmation and hours plumbing use shared textbook fragments; SI thresholds from the registry.
WITH {{> run_proof_rp_fan}},
{{> dmp1_h}},
{{> dmp1_fault_base}},
{{> elapsed_hold}},
{{> confirm_streak}},
{{> skip_required}},
{{> final_confirmed_proof_active}}
{{> output_gated}}

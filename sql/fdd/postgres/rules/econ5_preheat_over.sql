-- ECON-5: Preheat over-conditioning vs OAT / SAT setpoint
-- Fault: preheat discharge above max(OAT, SAT SP) by PREHEAT_OVER while heating valve is open.
-- Target discharge follows economizer preheat logic: OAT when OAT > SAT SP, else SAT SP.
-- Confirmation and hours plumbing use shared textbook fragments.
WITH {{> run_proof_rp_fan}},
{{> econ5_preheat_h}},
{{> textbook_startup_fan}},
{{> econ5_fault_base}},
{{> textbook_confirm_tail}}
{{> output_gated}}

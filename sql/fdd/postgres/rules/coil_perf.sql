-- COIL-PERF: Coil commanded open without minimum air-side delta-T
-- Fault: heating or cooling valve open without heat_rise or cool_drop ≥ MIN_DT (fan on).
-- Temperature pairs follow coil sensors, then AHU mixed→SAT, VAV inlet→discharge, or zone→SAT.
-- Confirmation and hours plumbing use shared textbook fragments.
WITH {{> run_proof_rp_fan}},
{{> coil_perf_h}},
{{> coil_perf_pairs}},
{{> coil_perf_fault_base}},
{{> textbook_confirm_proof_tail}}
{{> coil_perf_output}}

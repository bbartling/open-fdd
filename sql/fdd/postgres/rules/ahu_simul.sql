-- AHU-SIMUL: Heating and cooling valves open together
-- Valve positions are commanded fractions 0–1 from the input contract.
-- Fault: heating and cooling valve commands both above VALVE_OPEN_PCT while fan is on.
-- Simultaneous heating and cooling wastes energy and fights the temperature loop.
-- Confirmation and hours plumbing use shared textbook fragments; SI thresholds from the registry.
WITH {{> run_proof_rp_fan}},
{{> ahu_simul_h}},
{{> ahu_simul_fault_base}},
{{> elapsed_hold}},
{{> confirm_streak}},
{{> skip_required}},
{{> final_confirmed_proof_active}}
{{> output_gated}}

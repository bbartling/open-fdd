-- AHU-SATDEV: Supply air temperature deviation from setpoint
-- Fault: |discharge_air_temperature − discharge_air_temperature_setpoint| > SAT_DEV_ERR.
-- Assessed only after fan startup holdoff and when fan proof is known or gated off.
-- Confirmation and hours plumbing use shared textbook fragments.
WITH {{> run_proof_rp_fan}},
{{> ahu_satdev_fan_h}},
{{> textbook_startup_fan}},
{{> ahu_satdev_fault_base}},
{{> elapsed_hold}},
{{> confirm_streak}},
{{> skip_required}},
{{> final_confirmed_proof_active}}
{{> output_gated}}

-- ECON-3: Mechanical cooling without integrated economizer
-- Fault: cooling valve open with OA damper low in favorable dry-bulb / dew-point weather.
WITH {{> run_proof_rp_fan}},
{{> wx_oa_asof}},
{{> wx_econ_dew_points}},
{{> econ3_weather_h}},
{{> textbook_startup_fan}},
{{> econ3_fault_base}},
{{> elapsed_hold}},
{{> confirm_streak}},
{{> skip_required}},
{{> final_confirmed_proof_active}}
{{> output_gated}}

-- ECON-7: Economizer OK but not economizing under favorable weather
WITH {{> run_proof_rp_fan}},
{{> wx_oa_asof}},
{{> wx_econ_dew_points}},
{{> econ7_h}},
{{> mech_proof_pick}},
{{> econ7_cooling_demand}},
{{> fan_startup_holdoff_demand}},
{{> econ7_fault_base}},
{{> elapsed_hold}},
{{> confirm_streak}},
{{> skip_required}},
{{> final_confirmed_proof_active}}
{{> output_gated}}

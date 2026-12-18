-- ECON-6: Economizer active in freezing outdoor weather
-- Fault: OA damper open above limit when web dry bulb is below ECON6_OAT_MAX.
-- Web dry bulb: weather_service_air_temperature on the row or wx as-of; not BAS outdoor_air_intake_temperature.
WITH {{> run_proof_rp_fan}},
{{> wx_oa_asof}},
{{> econ6_freeze_h}},
{{> textbook_startup_fan}},
{{> econ6_fault_base}},
{{> elapsed_hold}},
{{> confirm_streak}},
{{> skip_required}},
{{> final_confirmed_proof_active}}
{{> output_gated}}

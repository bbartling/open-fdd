-- ECON-6: Economizer active in freezing outdoor weather
-- Fault: OA damper open above limit when web dry bulb is below ECON6_OAT_MAX.
-- Web dry bulb from equipment weather column or wx as-of; not BAS outdoor_air_intake_temperature.
WITH {{> run_proof_rp_fan}},
{{> wx_oa_asof}},
{{> econ6_freeze_h}},
{{> textbook_startup_fan}},
{{> econ6_fault_base}},
{{> textbook_confirm_tail}}
{{> output_gated}}

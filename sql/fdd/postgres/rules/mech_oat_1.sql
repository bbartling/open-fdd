-- MECH-OAT-1: Mechanical cooling below 15.6 °C web outdoor dry bulb
-- Fault: resolved mechanical cooling proof active when weather_service_air_temperature < MECH_OAT_MAX.
-- Web OAT only; plant run proof picks chiller, pump, or valve roles from the model.
-- Confirmation and hours plumbing use shared textbook fragments.
WITH {{> wx_oa_asof}},
{{> mech_oat_h}},
{{> mech_proof_pick}},
{{> mech_oat_fault_base}},
{{> textbook_confirm_plain_tail}}
{{> mech_oat_output}}

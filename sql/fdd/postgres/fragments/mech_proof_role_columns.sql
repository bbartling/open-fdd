-- Mechanical-cooling proof candidates on history h ({{> mech_proof_role_columns}}).
CASE WHEN h.compressor_operating_status IS NULL THEN NULL WHEN h.compressor_operating_status > 0.05 THEN 1 ELSE 0 END AS compressor_on,
CASE WHEN h.chiller_operating_status IS NULL THEN NULL WHEN h.chiller_operating_status > 0.05 THEN 1 ELSE 0 END AS chiller_on,
CASE WHEN h.chiller_electric_current IS NULL THEN NULL WHEN h.chiller_electric_current > {{MECH_AMPS_MIN}} THEN 1 ELSE 0 END AS chiller_amps_on,
CASE WHEN h.chiller_electric_power IS NULL THEN NULL WHEN h.chiller_electric_power > {{MECH_POWER_KW_MIN}} THEN 1 ELSE 0 END AS chiller_kw_on

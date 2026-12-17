-- Chilled-plant run proof with amps/power fallback (CHW-1 h/proof AS proof_on).
CASE
  WHEN pump_operating_status IS NOT NULL THEN CASE WHEN pump_operating_status > 0.05 THEN 1 ELSE 0 END
  WHEN chiller_operating_status IS NOT NULL THEN CASE WHEN chiller_operating_status > 0.05 THEN 1 ELSE 0 END
  WHEN chiller_electric_current IS NOT NULL THEN CASE WHEN chiller_electric_current > 0.5 THEN 1 ELSE 0 END
  WHEN chiller_electric_power IS NOT NULL THEN CASE WHEN chiller_electric_power > 0.5 THEN 1 ELSE 0 END
  WHEN chilled_water_volume_flow_rate IS NOT NULL THEN CASE WHEN chilled_water_volume_flow_rate > 0.0630902 THEN 1 ELSE 0 END
  WHEN pump IS NOT NULL THEN CASE WHEN pump > 0.5 THEN 1 ELSE 0 END
  WHEN operating_status IS NOT NULL THEN CASE WHEN operating_status > 0.05 THEN 1 ELSE 0 END
  ELSE NULL
END

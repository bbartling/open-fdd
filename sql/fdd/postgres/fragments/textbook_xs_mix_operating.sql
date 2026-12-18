-- XS-MIX run proof, envelope inputs, assessment join ({{> textbook_xs_mix_operating}}).
{{> run_proof_rp_status}},
{{> xs_mix_inputs}},
scoped AS (
  SELECT h.equipment_id, h.timestamp_utc, h.operating_status, h.mixed_air_temperature, h.env_lo, h.env_hi, h.fan_on, i.assessment
  FROM h
  JOIN inputs i ON i.equipment_id = h.equipment_id
)

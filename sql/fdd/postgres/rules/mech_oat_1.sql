-- MECH-OAT-1: Mechanical cooling below cold outdoor limit
WITH {{> textbook_mech_oat_operating}},
base AS (
  SELECT h.equipment_id, h.timestamp_utc,
    CAST(CASE
      WHEN h.weather_service_air_temperature IS NULL THEN NULL
      WHEN h.weather_service_air_temperature >= {{MECH_OAT_MAX}} THEN 0
      WHEN pp.proof_kind = 1 AND h.compressor_on = 1 THEN 1
      WHEN pp.proof_kind = 2 AND h.chiller_on = 1 THEN 1
      WHEN pp.proof_kind = 3 AND h.chiller_amps_on = 1 THEN 1
      WHEN pp.proof_kind = 4 AND h.chiller_kw_on = 1 THEN 1
      ELSE 0 END AS INT) AS raw_fault
  FROM h
  JOIN proof_pick pp ON pp.equipment_id = h.equipment_id
),
{{> textbook_confirm_plain_tail}}
{{> mech_oat_output}}

-- MECH-OAT-1 fault when mechanical cooling proven on below OAT limit ({{> mech_oat_fault_base}}).
base AS (
  SELECT h.equipment_id, h.timestamp_utc,
    CAST(CASE
      WHEN h.weather_service_air_temperature IS NULL THEN 0
      WHEN h.weather_service_air_temperature >= {{MECH_OAT_MAX}} THEN 0
      {{> mech_proof_fault_when}}
      ELSE 0 END AS INT) AS raw_fault
  FROM h
  JOIN proof_pick pp ON pp.equipment_id = h.equipment_id
)

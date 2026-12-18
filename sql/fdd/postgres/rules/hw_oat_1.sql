-- HW-OAT-1: hot-water plant on above summer web OAT
WITH {{> hw_oat_weather_chain}},
base AS (
  SELECT
    h.equipment_id,
    h.timestamp_utc,
    i.assessment,
    CASE WHEN h.weather_service_air_temperature IS NOT NULL AND (h.c1 IS NOT NULL OR h.c2 IS NOT NULL) THEN 1 ELSE 0 END AS known,
    CAST(CASE
      WHEN h.weather_service_air_temperature IS NULL THEN 0
      WHEN h.weather_service_air_temperature <= {{HW_OAT_MIN}} THEN 0
      WHEN h.c1 = 1 OR h.c2 = 1 THEN 1
      ELSE 0
    END AS INT) AS raw_fault
  FROM h
  JOIN inputs i ON i.equipment_id = h.equipment_id
),
{{> elapsed_hold}},
{{> hw_oat_confirm_output}}

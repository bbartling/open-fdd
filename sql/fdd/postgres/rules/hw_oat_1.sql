-- HW-OAT-1: hot-water plant on above summer web OAT
WITH {{> hw_oat_weather_chain}},
base AS (
  SELECT
    h.equipment_id,
    h.timestamp_utc,
    i.assessment,
    CASE WHEN h.weather_service_air_temperature IS NOT NULL
          AND (h.pump_operating_status IS NOT NULL OR h.supply_hot_water_temperature IS NOT NULL)
         THEN 1 ELSE 0 END AS known,
    CASE WHEN h.weather_service_air_temperature > {{HW_OAT_MIN}}
          AND (h.pump_operating_status > 0.05
               OR h.supply_hot_water_temperature > {{HW_ON_MIN}})
         THEN 1 ELSE 0 END AS raw_fault
  FROM h
  JOIN inputs i ON i.equipment_id = h.equipment_id
),
{{> elapsed_hold}},
{{> hw_oat_confirm_output}}

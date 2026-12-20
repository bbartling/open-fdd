-- CHW hydronic inputs for supply-temp fault CHW-3 ({{> plant_chw_supply_h}}).
h AS (
  SELECT
    operating_status,
    equipment_id,
    timestamp_utc,
    supply_chilled_water_temperature, supply_chilled_water_temperature_setpoint,
    chilled_water_pump_command AS pump,
    pump_operating_status, chiller_operating_status, chilled_water_volume_flow_rate
  FROM history
)

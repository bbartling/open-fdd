-- CHW plant inputs for proof-on and delta-T fault ({{> plant_chw_proof_h}}).
h AS (
  SELECT
    operating_status,
    equipment_id,
    timestamp_utc,
    supply_chilled_water_temperature, return_chilled_water_temperature,
    chilled_water_pump_command AS pump,
    chiller_operating_status,
    chiller_electric_current,
    chiller_electric_power,
    chilled_water_volume_flow_rate,
    pump_operating_status
  FROM history
)

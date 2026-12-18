-- CHW hydronic inputs for DP fault CHW-2 ({{> plant_chw_hydronic_h}}).
h AS (
  SELECT
    operating_status,
    equipment_id,
    timestamp_utc,
    chilled_water_pressure_delta, chilled_water_pressure_delta_setpoint,
    chilled_water_pump_command AS pump,
    pump_operating_status, chiller_operating_status, chilled_water_volume_flow_rate
  FROM history
)

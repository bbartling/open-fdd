-- CHW plant inputs for flow-at-max-pump fault ({{> plant_chw_flow_h}}).
h AS (
  SELECT
    operating_status,
    equipment_id,
    timestamp_utc,
    chilled_water_volume_flow_rate,
    chilled_water_pump_command AS pump,
    pump_operating_status, chiller_operating_status
  FROM history
)

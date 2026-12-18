-- ECON-4 mixed-air inputs and OA fraction thresholds ({{> econ4_oa_h}}).
h AS (
  SELECT h.operating_status, h.equipment_id, h.timestamp_utc,
    h.mixed_air_temperature, h.return_air_temperature,
    {{> effective_oa}} AS outdoor_air_intake_temperature,
    h.outdoor_air_intake_damper_position_command,
    h.supply_fan_command, h.supply_fan_operating_status,
    {{> oa_fraction_threshold_columns}}
    {{> fan_on_else_null}} AS fan_on
  FROM history h
  LEFT JOIN wx_oa_asof wx_oa ON wx_oa.timestamp_utc = h.timestamp_utc
)

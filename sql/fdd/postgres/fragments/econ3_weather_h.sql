-- ECON-3 weather and valve inputs ({{> econ3_weather_h}}).
h AS (
  SELECT operating_status, h.equipment_id, h.timestamp_utc,
    {{> wx_same_source_air_temperature}} AS weather_service_air_temperature,
    {{> wx_same_source_air_dew_point_temperature}} AS weather_service_air_dew_point_temperature,
    h.outdoor_air_intake_damper_position_command AS oa_d,
    h.cooling_valve_position_command AS clg,
    h.supply_fan_command, h.supply_fan_operating_status,
    {{> fan_on_else_null}} AS fan_on
  FROM history h
  LEFT JOIN wx_oa_asof wx_oa ON wx_oa.timestamp_utc = h.timestamp_utc
  LEFT JOIN wx_web_oa_dp_points wx_dp ON wx_dp.ref_ts = wx_oa.ref_ts
)

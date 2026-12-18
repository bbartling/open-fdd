-- FILTER-LOAD sample inputs and fan gate ({{> filter_load_h}}).
h AS (
  SELECT operating_status, equipment_id, timestamp_utc,
    filter_air_pressure_delta, supply_fan_electric_power, discharge_air_volume_flow_rate,
    CASE
      WHEN supply_fan_operating_status IS NOT NULL THEN CASE WHEN supply_fan_operating_status > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
      WHEN supply_fan_command IS NOT NULL THEN CASE WHEN supply_fan_command > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
      ELSE 1
    END AS fan_on,
    EXTRACT(EPOCH FROM (
      LEAD(timestamp_utc) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc) - timestamp_utc
    )) AS dt_seconds
  FROM history
)

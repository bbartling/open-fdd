-- XS-CLIP: fan-gated sample values per role (requires history).
v AS (
  SELECT
    equipment_id,
    timestamp_utc,
    zone_air_co2 AS v1,
    CASE WHEN supply_fan_operating_status IS NOT NULL THEN CASE WHEN supply_fan_operating_status > {{FAN_ON_MIN}} THEN discharge_air_static_pressure END
         WHEN supply_fan_command IS NOT NULL THEN CASE WHEN supply_fan_command > {{FAN_ON_MIN}} THEN discharge_air_static_pressure END
         WHEN operating_status IS NOT NULL THEN CASE WHEN operating_status > 0.05 THEN discharge_air_static_pressure END
         ELSE discharge_air_static_pressure END AS v2,
    CASE WHEN supply_fan_operating_status IS NOT NULL THEN CASE WHEN supply_fan_operating_status > {{FAN_ON_MIN}} THEN discharge_air_volume_flow_rate END
         WHEN supply_fan_command IS NOT NULL THEN CASE WHEN supply_fan_command > {{FAN_ON_MIN}} THEN discharge_air_volume_flow_rate END
         WHEN operating_status IS NOT NULL THEN CASE WHEN operating_status > 0.05 THEN discharge_air_volume_flow_rate END
         ELSE discharge_air_volume_flow_rate END AS v3,
    CASE WHEN zone_air_co2 IS NULL AND discharge_air_static_pressure IS NULL AND discharge_air_volume_flow_rate IS NULL THEN 0 ELSE 1 END AS has_role
  FROM history
)

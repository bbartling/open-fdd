-- GENERATED COPY of sql/analytics/fragments/pid_hunting_proxy_p0.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
src AS (
  SELECT s.point_key, p.equipment_id, p.role, {ts_ms} AS t, CAST(s.value AS DOUBLE PRECISION) AS value
  FROM fdd.input_sample s
  JOIN fdd.point p ON p.site_id = s.site_id AND p.point_key = s.point_key
  WHERE s.site_id = {site_id}{point_filter}
    AND p.role IN ('cooling_valve_position_command', 'heating_valve_position_command', 'outdoor_air_intake_damper_position_command', 'supply_fan_command', 'discharge_air_static_pressure', 'discharge_air_temperature', 'zone_air_temperature')
)

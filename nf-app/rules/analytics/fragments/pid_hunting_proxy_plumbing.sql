-- GENERATED COPY of sql/analytics/fragments/pid_hunting_proxy_plumbing.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
src AS (
  SELECT s.point_key, p.equipment_id, p.role, {ts_ms} AS t, CAST(s.value AS DOUBLE PRECISION) AS value
  FROM fdd.input_sample s
  JOIN fdd.point p ON p.site_id = s.site_id AND p.point_key = s.point_key
  WHERE s.site_id = {site_id}{point_filter}
    AND p.role IN ('cooling_valve_position_command', 'heating_valve_position_command', 'outdoor_air_intake_damper_position_command', 'supply_fan_command', 'discharge_air_static_pressure', 'discharge_air_temperature', 'zone_air_temperature')
),
win AS (
  SELECT point_key, equipment_id, role, value FROM src WHERE 1 = 1{window_filter}
),
mean AS (
  SELECT point_key, COUNT(*) AS n, AVG(value) AS avg_val, MIN(value) AS min_val, MAX(value) AS max_val FROM win GROUP BY point_key
),
stats AS (
  SELECT w.point_key, w.equipment_id, w.role, MAX(m.n) AS n, MAX(m.avg_val) AS avg_val,
         CASE WHEN MAX(m.min_val) = MAX(m.max_val) THEN 0.0
              ELSE SUM((w.value - m.avg_val) * (w.value - m.avg_val)) / (MAX(m.n) - 1) END AS var_val
  FROM win w JOIN mean m ON m.point_key = w.point_key
  WHERE m.n >= 12
  GROUP BY w.point_key, w.equipment_id, w.role
)

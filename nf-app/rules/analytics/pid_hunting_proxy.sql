-- GENERATED COPY of sql/analytics/pid_hunting_proxy.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
-- Control-loop hunting proxy: spread and is_hunting per command/setpoint.
-- Placeholders become checked literals at render; portable SQL over fdd.input_sample.
-- Compared as variance > limit^2; limits match the legacy hunting screen.
WITH {{> pid_hunting_proxy_p0 }},
{{> pid_hunting_proxy_p1 }},
{{> pid_hunting_proxy_p2 }}
SELECT point_key, equipment_id, role, n, avg_val, var_val,
       CASE WHEN n >= 24 AND var_val >
            (CASE WHEN role IN ('discharge_air_temperature', 'zone_air_temperature') THEN 19.75308641975309
                  WHEN role = 'discharge_air_static_pressure' THEN 3962966.1184
                  ELSE 0.0064 END)
            THEN 1 ELSE 0 END AS is_hunting
FROM stats
ORDER BY var_val DESC, point_key

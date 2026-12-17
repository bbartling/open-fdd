-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- Sensor-series input and output are keyed by the bound point UUID, not the role.
WITH {{> sv_sweep_through_valid}},
{{> sv_sweep_rate_confirm}}
{{> sv_sweep_per_sensor_select}}

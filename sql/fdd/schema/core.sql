-- Open-FDD core schema, core_version 5. The one set of tables Open-FDD (NF Timescale) and every downstream app share.
-- Idempotent. Open-FDD owns every byte; applications vendor this file unchanged (compare bytes, never edit).
-- No hypertable calls and no app policy here: an application that wants hypertables adds them itself
-- (NF install.sql makes fdd.rule_result a hypertable on window_end, which is part of its primary key).
-- Samples are NOT part of the core: each application exposes its own as the view fdd.input_sample
-- (see "sources" in sql/fdd/input_contract.json).
CREATE SCHEMA IF NOT EXISTS fdd;

-- One row per bound point. NF: synced by the fdd hook from the Haystack model. Downstream apps: their point store.
CREATE TABLE IF NOT EXISTS fdd.point (
  site_id      text NOT NULL,
  point_key    text NOT NULL,                       -- NF point uuid | downstream openfdd_key; unique within site_id
  equipment_id text,
  role         text,                                -- history column / sensor role (input_contract.json)
  role_source  text,
  kind         text NOT NULL DEFAULT 'numeric' CHECK (kind IN ('numeric','bool','text')),
  unit         text,                                -- SI unit of fdd.input_sample.value (DEG_C, PA, L-PER-SEC, KiloW, KiloW-HR, A, PPM, NUM, PERCENT, bool, PERCENT_RH)
  source_unit  text,                                -- native unit when conversion happens at read time (NF), else NULL
  si_scale     double precision NOT NULL DEFAULT 1 CHECK (si_scale > 0 AND si_scale < 'Infinity'),
  si_offset    double precision NOT NULL DEFAULT 0 CHECK (abs(si_offset) < 'Infinity'),   -- value_si = value * si_scale + si_offset
  haystack_id  text,
  attrs        jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(attrs) = 'object'),        -- markers, dis, deviceRef, ...
  updated_at   timestamptz NOT NULL DEFAULT current_timestamp,
  PRIMARY KEY (site_id, point_key)
);
CREATE INDEX IF NOT EXISTS point_equipment_role_idx ON fdd.point (site_id, equipment_id, role);

-- One row per (site, equipment, rule, subject, window, rule, config). Upsert key = PK (idempotent re-run).
CREATE TABLE IF NOT EXISTS fdd.rule_result (
  result_id            bigint GENERATED ALWAYS AS IDENTITY,     -- stable handle for APIs/UI; not unique across hypertable chunks, never a FK target
  site_id              text NOT NULL,
  equipment_id         text NOT NULL,
  rule_id              text NOT NULL,
  subject_key          text NOT NULL DEFAULT '',                -- sensor sweeps: point_key; '' = equipment level
  window_start         timestamptz NOT NULL,
  window_end           timestamptz NOT NULL CHECK (window_end > window_start),
  rule_hash            text NOT NULL DEFAULT '',
  config_hash          text NOT NULL DEFAULT '',
  config_revision      bigint,
  effective_parameters jsonb NOT NULL DEFAULT '{}',             -- includes confirm_min
  poll_seconds         double precision NOT NULL DEFAULT 300 CHECK (poll_seconds >= 1 AND poll_seconds < 'Infinity'),
  status               text NOT NULL CHECK (status IN ('PASS','FAULT','INCONCLUSIVE','SKIPPED','ERROR','STALE','METRIC')),   -- METRIC: a statistic rule (no fault_hours), #1707
  reason               text,
  fault_hours          double precision,                        -- NULL = not assessable
  covered_hours        double precision,
  fault_pct            double precision,
  role                 text,                                    -- sensor_role for sweeps
  engine               text,                                    -- 'timescale' | 'postgres-sql' | ...
  metrics              jsonb NOT NULL DEFAULT '{}',
  diagnostics          jsonb NOT NULL DEFAULT '{}',             -- sample_count, aggregates, provenance revisions, intervals:[{kind,start,end,...}]
  source_watermark     timestamptz,
  created_at           timestamptz NOT NULL DEFAULT current_timestamp,
  PRIMARY KEY (site_id, equipment_id, rule_id, subject_key, window_start, window_end, rule_hash, config_hash)
);
CREATE INDEX IF NOT EXISTS rule_result_site_rule_idx ON fdd.rule_result (site_id, rule_id, window_end DESC);
CREATE INDEX IF NOT EXISTS rule_result_latest_idx    ON fdd.rule_result (site_id, equipment_id, rule_id, subject_key, created_at DESC);

-- Tuning: append-only revisions, at most one active per scope. site_id '' = global.
CREATE TABLE IF NOT EXISTS fdd.rule_config (
  site_id    text NOT NULL,
  rule_id    text NOT NULL,
  scope_key  text NOT NULL,                                     -- 'site' or application-encoded exact equipment scope
  revision   bigint NOT NULL,
  parameters jsonb NOT NULL CHECK (jsonb_typeof(parameters) = 'object'),
  active     boolean NOT NULL DEFAULT false,
  created_at timestamptz NOT NULL DEFAULT current_timestamp,
  created_by text NOT NULL,
  PRIMARY KEY (site_id, rule_id, scope_key, revision)
);
CREATE UNIQUE INDEX IF NOT EXISTS rule_config_one_active ON fdd.rule_config (site_id, rule_id, scope_key) WHERE active;
-- Activation is one transaction: UPDATE ... SET active = false WHERE (site, rule, scope) AND active; then set the new revision active.
-- Add application authorization/RLS policies appropriate to your identity system.

-- core_version 5 (#1812): rename stored roles through legacy_keys and scale saved fraction
-- thresholds once. Read-only classification (fdd.core_migration_status) decides which databases
-- are safe to touch. A point row is legacy when its role is still a legacy key, or when a percent
-- role still has si_scale 0.01 (the pre-v5 percent-to-fraction factor). Any other stored role is
-- modern: a canonical percent role with si_scale 1 is already percent and must not be multiplied
-- by 100. A saved percent tuning value in (0, 1] is legacy; a value above 1 is already percent.
-- Empty data is stamped core_version 5 and not rescaled, the same as modern data.
-- Mixed legacy and modern rows raise and change nothing.
-- A second run sees core_version >= 5 and changes nothing. NF history samples are not rewritten.
CREATE TABLE IF NOT EXISTS fdd.schema_meta (
  id integer PRIMARY KEY CHECK (id = 1),
  core_version integer NOT NULL
);

CREATE OR REPLACE FUNCTION fdd.core_migration_status()
RETURNS TABLE (
  schema_version integer,
  core_version integer,
  point_legacy bigint,
  point_modern bigint,
  config_legacy bigint,
  config_modern bigint,
  shape text
)
LANGUAGE plpgsql
STABLE
AS $fn$
DECLARE
  v_schema integer;
  v_core integer;
  v_point_legacy bigint := 0;
  v_point_modern bigint := 0;
  v_config_legacy bigint := 0;
  v_config_modern bigint := 0;
  v_shape text;
BEGIN
  -- Read-only. Missing relations contribute no rows; this function never inserts or updates.
  IF to_regclass('openfdd.config') IS NOT NULL THEN
    EXECUTE $q$SELECT (value #>> '{}')::integer FROM openfdd.config WHERE key = 'schema_version'$q$
      INTO v_schema;
  END IF;
  IF to_regclass('fdd.schema_meta') IS NOT NULL THEN
    EXECUTE 'SELECT core_version FROM fdd.schema_meta WHERE id = 1' INTO v_core;
  END IF;
  IF to_regclass('fdd.point') IS NOT NULL THEN
    EXECUTE $point$
-- <<point_shape>>
SELECT
  count(*) FILTER (WHERE is_legacy)::bigint AS point_legacy,
  count(*) FILTER (WHERE is_modern)::bigint AS point_modern
FROM (
  SELECT
    (
      role = ANY (ARRAY[
    'ahu_sat', 'ahu_test_mode_command', 'boiler_run_status', 'boiler_status', 'building_ahu_load_satisfied',
    'building_air_handling_unit_load_satisfied', 'building_zone_load_satisfied', 'chilled_water_differential_pressure',
    'chilled_water_differential_pressure_setpoint', 'chilled_water_flow', 'chilled_water_pump_run_status',
    'chilled_water_return_temperature', 'chilled_water_supply_temperature', 'chilled_water_supply_temperature_setpoint',
    'chiller_amps', 'chiller_cmd', 'chiller_current', 'chiller_electric_current_magnitude', 'chiller_power',
    'chiller_run_status', 'chiller_status', 'chw_dp', 'chw_dp_sp', 'chw_flow', 'chw_pump_cmd', 'chw_pump_status',
    'chw_reset_request_sum', 'chw_return_t', 'chw_supply_sp', 'chw_supply_t', 'clg_available', 'clg_valve_pct',
    'compressor_run_status', 'compressor_status', 'condenser_water_return_temperature', 'condenser_water_supply_temperature',
    'control_loop_enabled', 'cooling_air_flow_maximum', 'cooling_air_flow_setpoint', 'cooling_available', 'cooling_coil_entering_temp',
    'cooling_coil_entering_temperature', 'cooling_coil_leaving_temp', 'cooling_coil_leaving_temperature', 'cooling_sp',
    'cooling_temperature_setpoint', 'cooling_valve_command', 'cw_pump_cmd', 'cw_return_t', 'cw_supply_t', 'damper_cmd',
    'damper_command', 'damper_pct', 'discharge_air_damper_position', 'discharge_air_flow', 'discharge_air_volumetric_flow',
    'duct_static', 'duct_static_pressure', 'duct_static_pressure_reset_request_count', 'duct_static_pressure_setpoint',
    'duct_static_sp', 'electric_kw', 'electric_kwh', 'equipment_run_proof', 'fan_cmd', 'fan_elec_power', 'fan_power',
    'fan_status', 'filter_diff_pressure', 'filter_differential_pressure', 'filter_dp', 'flush_mode_command',
    'freeze_protection_status', 'heating_coil_entering_temp', 'heating_coil_entering_temperature', 'heating_coil_leaving_temp',
    'heating_coil_leaving_temperature', 'heating_sp', 'heating_temperature_setpoint', 'heating_valve_command',
    'hot_water_return_temperature', 'hot_water_supply_temperature', 'htg_valve_pct', 'hw_reset_request_sum',
    'hw_return_t', 'hw_supply_t', 'kwh', 'loop_enabled', 'ma_h', 'mat', 'min_flow_sp', 'minimum_airflow_setpoint',
    'oa_damper_pct', 'oa_h', 'oa_t', 'occ_mode', 'occupancy_mode', 'outside_air_damper_command', 'outside_air_humidity',
    'outside_air_relative_humidity', 'outside_air_temperature', 'preheat_leave_t', 'preheat_leaving_air_temperature',
    'pump_run_status', 'pump_status', 'ra_h', 'rat', 'reheat_valve_command', 'reheat_valve_pct', 'reheat_valve_position',
    'return_air_damper_command', 'return_air_damper_position', 'return_fan', 'run_proof', 'run_status', 'sa_h',
    'sat', 'sat_sp', 'smoke_alarm_status', 'static_reset_request', 'supply_air_relative_humidity', 'supply_fan_power',
    'supply_fan_run_status', 'terminal_units_total_airflow', 'tower_fan_cmd', 'utility_electric_energy', 'vav_discharge_t',
    'vav_inlet_t', 'vav_max_cooling_mode_command', 'vav_total_flow', 'weather_service_outside_air_dewpoint_temperature',
    'weather_service_outside_air_relative_humidity', 'weather_service_outside_air_temperature', 'weather_service_outside_air_wetbulb_temperature',
    'web_oa_dp', 'web_oa_h', 'web_oa_t', 'web_wb_t', 'zone_air_co2_concentration', 'zone_air_temp_sp', 'zone_air_volumetric_flow',
    'zone_airflow', 'zone_airflow_setpoint', 'zone_airflow_sp', 'zone_co2', 'zone_flow', 'zone_rh', 'zone_t'
  ])
      OR (role = ANY (ARRAY['cooling_valve_position', 'cooling_valve_position_command', 'damper_position', 'damper_position_command', 'heating_valve_position', 'heating_valve_position_command', 'outdoor_air_intake_damper_position', 'outdoor_air_intake_damper_position_command', 'return_damper_position', 'return_damper_position_command', 'supply_fan_speed_command', 'terminal_unit_heating_valve_position_command']) AND abs(si_scale - 0.01) < 1e-9)
    ) AS is_legacy,
    (
      role IS NOT NULL AND btrim(role) <> ''
      AND NOT (
        role = ANY (ARRAY[
    'ahu_sat', 'ahu_test_mode_command', 'boiler_run_status', 'boiler_status', 'building_ahu_load_satisfied',
    'building_air_handling_unit_load_satisfied', 'building_zone_load_satisfied', 'chilled_water_differential_pressure',
    'chilled_water_differential_pressure_setpoint', 'chilled_water_flow', 'chilled_water_pump_run_status',
    'chilled_water_return_temperature', 'chilled_water_supply_temperature', 'chilled_water_supply_temperature_setpoint',
    'chiller_amps', 'chiller_cmd', 'chiller_current', 'chiller_electric_current_magnitude', 'chiller_power',
    'chiller_run_status', 'chiller_status', 'chw_dp', 'chw_dp_sp', 'chw_flow', 'chw_pump_cmd', 'chw_pump_status',
    'chw_reset_request_sum', 'chw_return_t', 'chw_supply_sp', 'chw_supply_t', 'clg_available', 'clg_valve_pct',
    'compressor_run_status', 'compressor_status', 'condenser_water_return_temperature', 'condenser_water_supply_temperature',
    'control_loop_enabled', 'cooling_air_flow_maximum', 'cooling_air_flow_setpoint', 'cooling_available', 'cooling_coil_entering_temp',
    'cooling_coil_entering_temperature', 'cooling_coil_leaving_temp', 'cooling_coil_leaving_temperature', 'cooling_sp',
    'cooling_temperature_setpoint', 'cooling_valve_command', 'cw_pump_cmd', 'cw_return_t', 'cw_supply_t', 'damper_cmd',
    'damper_command', 'damper_pct', 'discharge_air_damper_position', 'discharge_air_flow', 'discharge_air_volumetric_flow',
    'duct_static', 'duct_static_pressure', 'duct_static_pressure_reset_request_count', 'duct_static_pressure_setpoint',
    'duct_static_sp', 'electric_kw', 'electric_kwh', 'equipment_run_proof', 'fan_cmd', 'fan_elec_power', 'fan_power',
    'fan_status', 'filter_diff_pressure', 'filter_differential_pressure', 'filter_dp', 'flush_mode_command',
    'freeze_protection_status', 'heating_coil_entering_temp', 'heating_coil_entering_temperature', 'heating_coil_leaving_temp',
    'heating_coil_leaving_temperature', 'heating_sp', 'heating_temperature_setpoint', 'heating_valve_command',
    'hot_water_return_temperature', 'hot_water_supply_temperature', 'htg_valve_pct', 'hw_reset_request_sum',
    'hw_return_t', 'hw_supply_t', 'kwh', 'loop_enabled', 'ma_h', 'mat', 'min_flow_sp', 'minimum_airflow_setpoint',
    'oa_damper_pct', 'oa_h', 'oa_t', 'occ_mode', 'occupancy_mode', 'outside_air_damper_command', 'outside_air_humidity',
    'outside_air_relative_humidity', 'outside_air_temperature', 'preheat_leave_t', 'preheat_leaving_air_temperature',
    'pump_run_status', 'pump_status', 'ra_h', 'rat', 'reheat_valve_command', 'reheat_valve_pct', 'reheat_valve_position',
    'return_air_damper_command', 'return_air_damper_position', 'return_fan', 'run_proof', 'run_status', 'sa_h',
    'sat', 'sat_sp', 'smoke_alarm_status', 'static_reset_request', 'supply_air_relative_humidity', 'supply_fan_power',
    'supply_fan_run_status', 'terminal_units_total_airflow', 'tower_fan_cmd', 'utility_electric_energy', 'vav_discharge_t',
    'vav_inlet_t', 'vav_max_cooling_mode_command', 'vav_total_flow', 'weather_service_outside_air_dewpoint_temperature',
    'weather_service_outside_air_relative_humidity', 'weather_service_outside_air_temperature', 'weather_service_outside_air_wetbulb_temperature',
    'web_oa_dp', 'web_oa_h', 'web_oa_t', 'web_wb_t', 'zone_air_co2_concentration', 'zone_air_temp_sp', 'zone_air_volumetric_flow',
    'zone_airflow', 'zone_airflow_setpoint', 'zone_airflow_sp', 'zone_co2', 'zone_flow', 'zone_rh', 'zone_t'
  ])
        OR (role = ANY (ARRAY['cooling_valve_position', 'cooling_valve_position_command', 'damper_position', 'damper_position_command', 'heating_valve_position', 'heating_valve_position_command', 'outdoor_air_intake_damper_position', 'outdoor_air_intake_damper_position_command', 'return_damper_position', 'return_damper_position_command', 'supply_fan_speed_command', 'terminal_unit_heating_valve_position_command']) AND abs(si_scale - 0.01) < 1e-9)
      )
    ) AS is_modern
  FROM fdd.point
) AS s
-- <<end point_shape>>
$point$
      INTO v_point_legacy, v_point_modern;
  END IF;
  IF to_regclass('fdd.rule_config') IS NOT NULL THEN
    EXECUTE $config$
-- <<config_shape>>
SELECT
  count(*) FILTER (WHERE legacy_hit)::bigint AS config_legacy,
  count(*) FILTER (WHERE modern_hit)::bigint AS config_modern
FROM (
  SELECT
    (
      EXISTS (
        SELECT 1
          FROM jsonb_each(c.parameters) AS e(key, value)
         WHERE e.key = ANY (ARRAY['always_on_pct', 'clg_full_min', 'clg_inactive_max', 'clg_on_min', 'clg_open_min', 'command_min', 'damper_closed_max', 'damper_low', 'econ1_damper_max', 'econ2_damper', 'econ3_damper_hi', 'econ6_damper_max', 'econ7_damper_min', 'econ_full_open', 'econ_min_pos', 'eps_airflow', 'eps_vfd_spd', 'full_open_pct', 'htg_full_min', 'htg_on_min', 'htg_open_min', 'min_oa_frac', 'mode_valve_min', 'null_fraction', 'oa_damper_econ_low', 'position_error', 'reheat_cmd', 'reheat_pct', 'reset_slope', 'valve_open', 'valve_open_pct', 'valve_shut'])
           AND jsonb_typeof(e.value) = 'number'
           AND (e.value #>> '{}')::double precision > 1e-12
           AND (e.value #>> '{}')::double precision <= 1
      )
      OR EXISTS (
        SELECT 1
          FROM jsonb_each(COALESCE(c.parameters -> 'roles', '{}'::jsonb)) AS r(key, value)
         WHERE r.key = ANY (ARRAY[
    'ahu_sat', 'ahu_test_mode_command', 'boiler_run_status', 'boiler_status', 'building_ahu_load_satisfied',
    'building_air_handling_unit_load_satisfied', 'building_zone_load_satisfied', 'chilled_water_differential_pressure',
    'chilled_water_differential_pressure_setpoint', 'chilled_water_flow', 'chilled_water_pump_run_status',
    'chilled_water_return_temperature', 'chilled_water_supply_temperature', 'chilled_water_supply_temperature_setpoint',
    'chiller_amps', 'chiller_cmd', 'chiller_current', 'chiller_electric_current_magnitude', 'chiller_power',
    'chiller_run_status', 'chiller_status', 'chw_dp', 'chw_dp_sp', 'chw_flow', 'chw_pump_cmd', 'chw_pump_status',
    'chw_reset_request_sum', 'chw_return_t', 'chw_supply_sp', 'chw_supply_t', 'clg_available', 'clg_valve_pct',
    'compressor_run_status', 'compressor_status', 'condenser_water_return_temperature', 'condenser_water_supply_temperature',
    'control_loop_enabled', 'cooling_air_flow_maximum', 'cooling_air_flow_setpoint', 'cooling_available', 'cooling_coil_entering_temp',
    'cooling_coil_entering_temperature', 'cooling_coil_leaving_temp', 'cooling_coil_leaving_temperature', 'cooling_sp',
    'cooling_temperature_setpoint', 'cooling_valve_command', 'cw_pump_cmd', 'cw_return_t', 'cw_supply_t', 'damper_cmd',
    'damper_command', 'damper_pct', 'discharge_air_damper_position', 'discharge_air_flow', 'discharge_air_volumetric_flow',
    'duct_static', 'duct_static_pressure', 'duct_static_pressure_reset_request_count', 'duct_static_pressure_setpoint',
    'duct_static_sp', 'electric_kw', 'electric_kwh', 'equipment_run_proof', 'fan_cmd', 'fan_elec_power', 'fan_power',
    'fan_status', 'filter_diff_pressure', 'filter_differential_pressure', 'filter_dp', 'flush_mode_command',
    'freeze_protection_status', 'heating_coil_entering_temp', 'heating_coil_entering_temperature', 'heating_coil_leaving_temp',
    'heating_coil_leaving_temperature', 'heating_sp', 'heating_temperature_setpoint', 'heating_valve_command',
    'hot_water_return_temperature', 'hot_water_supply_temperature', 'htg_valve_pct', 'hw_reset_request_sum',
    'hw_return_t', 'hw_supply_t', 'kwh', 'loop_enabled', 'ma_h', 'mat', 'min_flow_sp', 'minimum_airflow_setpoint',
    'oa_damper_pct', 'oa_h', 'oa_t', 'occ_mode', 'occupancy_mode', 'outside_air_damper_command', 'outside_air_humidity',
    'outside_air_relative_humidity', 'outside_air_temperature', 'preheat_leave_t', 'preheat_leaving_air_temperature',
    'pump_run_status', 'pump_status', 'ra_h', 'rat', 'reheat_valve_command', 'reheat_valve_pct', 'reheat_valve_position',
    'return_air_damper_command', 'return_air_damper_position', 'return_fan', 'run_proof', 'run_status', 'sa_h',
    'sat', 'sat_sp', 'smoke_alarm_status', 'static_reset_request', 'supply_air_relative_humidity', 'supply_fan_power',
    'supply_fan_run_status', 'terminal_units_total_airflow', 'tower_fan_cmd', 'utility_electric_energy', 'vav_discharge_t',
    'vav_inlet_t', 'vav_max_cooling_mode_command', 'vav_total_flow', 'weather_service_outside_air_dewpoint_temperature',
    'weather_service_outside_air_relative_humidity', 'weather_service_outside_air_temperature', 'weather_service_outside_air_wetbulb_temperature',
    'web_oa_dp', 'web_oa_h', 'web_oa_t', 'web_wb_t', 'zone_air_co2_concentration', 'zone_air_temp_sp', 'zone_air_volumetric_flow',
    'zone_airflow', 'zone_airflow_setpoint', 'zone_airflow_sp', 'zone_co2', 'zone_flow', 'zone_rh', 'zone_t'
  ])
      )
    ) AS legacy_hit,
    (
      EXISTS (
        SELECT 1
          FROM jsonb_each(c.parameters) AS e(key, value)
         WHERE e.key = ANY (ARRAY['always_on_pct', 'clg_full_min', 'clg_inactive_max', 'clg_on_min', 'clg_open_min', 'command_min', 'damper_closed_max', 'damper_low', 'econ1_damper_max', 'econ2_damper', 'econ3_damper_hi', 'econ6_damper_max', 'econ7_damper_min', 'econ_full_open', 'econ_min_pos', 'eps_airflow', 'eps_vfd_spd', 'full_open_pct', 'htg_full_min', 'htg_on_min', 'htg_open_min', 'min_oa_frac', 'mode_valve_min', 'null_fraction', 'oa_damper_econ_low', 'position_error', 'reheat_cmd', 'reheat_pct', 'reset_slope', 'valve_open', 'valve_open_pct', 'valve_shut'])
           AND jsonb_typeof(e.value) = 'number'
           AND (e.value #>> '{}')::double precision > 1
      )
      OR EXISTS (
        SELECT 1
          FROM jsonb_each(COALESCE(c.parameters -> 'roles', '{}'::jsonb)) AS r(key, value)
         WHERE r.key = ANY (ARRAY[
    'air_handling_unit_discharge_air_temperature', 'air_handling_unit_load_satisfied_status', 'air_smoke_alarm_status',
    'air_temperature_low_limit_alarm_status', 'boiler_operating_status', 'chilled_water_pressure_delta', 'chilled_water_pressure_delta_setpoint',
    'chilled_water_pump_command', 'chilled_water_pump_operating_status', 'chilled_water_reset_request_count',
    'chilled_water_volume_flow_rate', 'chiller_command', 'chiller_electric_current', 'chiller_electric_power',
    'chiller_operating_status', 'compressor_operating_status', 'condenser_water_pump_command', 'cooling_coil_inlet_air_temperature',
    'cooling_coil_outlet_air_temperature', 'cooling_operating_mode_status', 'cooling_tower_fan_command', 'cooling_valve_position',
    'cooling_valve_position_command', 'damper_position', 'damper_position_command', 'discharge_air_relative_humidity',
    'discharge_air_static_pressure', 'discharge_air_static_pressure_reset_request_count', 'discharge_air_static_pressure_setpoint',
    'discharge_air_temperature', 'discharge_air_temperature_setpoint', 'discharge_air_volume_flow_rate', 'discharge_air_volume_flow_rate_maximum',
    'discharge_air_volume_flow_rate_minimum', 'discharge_air_volume_flow_rate_setpoint', 'electric_energy',
    'electric_power', 'filter_air_pressure_delta', 'heating_coil_inlet_air_temperature', 'heating_coil_outlet_air_temperature',
    'heating_valve_position', 'heating_valve_position_command', 'hot_water_reset_request_count', 'maximum_cooling_operating_mode_command',
    'mixed_air_relative_humidity', 'mixed_air_temperature', 'occupancy_status', 'operating_mode_status', 'operating_status',
    'outdoor_air_intake_damper_position', 'outdoor_air_intake_damper_position_command', 'outdoor_air_intake_relative_humidity',
    'outdoor_air_intake_temperature', 'preheat_heating_coil_outlet_air_temperature', 'pump_operating_status',
    'purge_operating_mode_command', 'return_air_relative_humidity', 'return_air_temperature', 'return_chilled_water_temperature',
    'return_condenser_water_temperature', 'return_damper_position', 'return_damper_position_command', 'return_fan_command',
    'return_hot_water_temperature', 'supply_chilled_water_temperature', 'supply_chilled_water_temperature_setpoint',
    'supply_condenser_water_temperature', 'supply_fan_command', 'supply_fan_electric_power', 'supply_fan_operating_status',
    'supply_fan_speed_command', 'supply_hot_water_temperature', 'terminal_unit_discharge_air_temperature',
    'terminal_unit_discharge_air_total_volume_flow_rate', 'terminal_unit_heating_valve_position_command', 'terminal_unit_inlet_air_temperature',
    'test_operating_mode_command', 'weather_service_air_dew_point_temperature', 'weather_service_air_relative_humidity',
    'weather_service_air_temperature', 'weather_service_air_wet_bulb_temperature', 'zone_air_co2', 'zone_air_relative_humidity',
    'zone_air_temperature', 'zone_air_temperature_setpoint', 'zone_cooling_air_temperature_setpoint', 'zone_heating_air_temperature_setpoint',
    'zone_load_satisfied_status'
  ])
      )
    ) AS modern_hit
  FROM fdd.rule_config AS c
  WHERE c.parameters <> '{}'::jsonb
) AS s
-- <<end config_shape>>
$config$
      INTO v_config_legacy, v_config_modern;
  END IF;
  v_shape := CASE
    WHEN v_point_legacy = 0 AND v_point_modern = 0 AND v_config_legacy = 0 AND v_config_modern = 0 THEN 'empty'
    WHEN (v_point_legacy > 0 OR v_config_legacy > 0) AND (v_point_modern > 0 OR v_config_modern > 0) THEN 'mixed'
    WHEN v_point_legacy > 0 OR v_config_legacy > 0 THEN 'legacy'
    ELSE 'modern'
  END;
  RETURN QUERY
  SELECT v_schema, v_core, v_point_legacy, v_point_modern, v_config_legacy, v_config_modern, v_shape;
END
$fn$;

DO $$
DECLARE
  st record;
  percent_roles text[] := ARRAY['cooling_valve_position', 'cooling_valve_position_command', 'damper_position', 'damper_position_command', 'heating_valve_position', 'heating_valve_position_command', 'outdoor_air_intake_damper_position', 'outdoor_air_intake_damper_position_command', 'return_damper_position', 'return_damper_position_command', 'supply_fan_speed_command', 'terminal_unit_heating_valve_position_command'];
  percent_keys text[] := ARRAY['always_on_pct', 'clg_full_min', 'clg_inactive_max', 'clg_on_min', 'clg_open_min', 'command_min', 'damper_closed_max', 'damper_low', 'econ1_damper_max', 'econ2_damper', 'econ3_damper_hi', 'econ6_damper_max', 'econ7_damper_min', 'econ_full_open', 'econ_min_pos', 'eps_airflow', 'eps_vfd_spd', 'full_open_pct', 'htg_full_min', 'htg_on_min', 'htg_open_min', 'min_oa_frac', 'mode_valve_min', 'null_fraction', 'oa_damper_econ_low', 'position_error', 'reheat_cmd', 'reheat_pct', 'reset_slope', 'valve_open', 'valve_open_pct', 'valve_shut'];
BEGIN
  SELECT * INTO st FROM fdd.core_migration_status();
  IF st.core_version IS NOT NULL AND st.core_version >= 5 THEN
    RETURN;
  END IF;
  IF st.shape = 'mixed' THEN
    RAISE EXCEPTION
      'fdd core migration refused: mixed legacy and modern rows (schema_version %, core_version %, point_legacy %, point_modern %, config_legacy %, config_modern %). core.sql will not rescale. Repair the rows, or set fdd.schema_meta.core_version to 5 when the stored values are already percent, then re-apply core.sql.',
      st.schema_version, st.core_version, st.point_legacy, st.point_modern, st.config_legacy, st.config_modern
      USING ERRCODE = 'data_exception';
  END IF;
  IF st.shape IN ('modern', 'empty') THEN
    INSERT INTO fdd.schema_meta (id, core_version) VALUES (1, 5)
    ON CONFLICT (id) DO UPDATE SET core_version = EXCLUDED.core_version;
    RETURN;
  END IF;

  UPDATE fdd.point AS p
     SET role = m.role
    FROM (VALUES
      ('ahu_sat', 'air_handling_unit_discharge_air_temperature'),
      ('ahu_test_mode_command', 'test_operating_mode_command'),
      ('boiler_run_status', 'boiler_operating_status'),
      ('boiler_status', 'boiler_operating_status'),
      ('building_ahu_load_satisfied', 'air_handling_unit_load_satisfied_status'),
      ('building_air_handling_unit_load_satisfied', 'air_handling_unit_load_satisfied_status'),
      ('building_zone_load_satisfied', 'zone_load_satisfied_status'),
      ('chilled_water_differential_pressure', 'chilled_water_pressure_delta'),
      ('chilled_water_differential_pressure_setpoint', 'chilled_water_pressure_delta_setpoint'),
      ('chilled_water_flow', 'chilled_water_volume_flow_rate'),
      ('chilled_water_pump_run_status', 'chilled_water_pump_operating_status'),
      ('chilled_water_return_temperature', 'return_chilled_water_temperature'),
      ('chilled_water_supply_temperature', 'supply_chilled_water_temperature'),
      ('chilled_water_supply_temperature_setpoint', 'supply_chilled_water_temperature_setpoint'),
      ('chiller_amps', 'chiller_electric_current'),
      ('chiller_cmd', 'chiller_command'),
      ('chiller_current', 'chiller_electric_current'),
      ('chiller_electric_current_magnitude', 'chiller_electric_current'),
      ('chiller_power', 'chiller_electric_power'),
      ('chiller_run_status', 'chiller_operating_status'),
      ('chiller_status', 'chiller_operating_status'),
      ('chw_dp', 'chilled_water_pressure_delta'),
      ('chw_dp_sp', 'chilled_water_pressure_delta_setpoint'),
      ('chw_flow', 'chilled_water_volume_flow_rate'),
      ('chw_pump_cmd', 'chilled_water_pump_command'),
      ('chw_pump_status', 'chilled_water_pump_operating_status'),
      ('chw_reset_request_sum', 'chilled_water_reset_request_count'),
      ('chw_return_t', 'return_chilled_water_temperature'),
      ('chw_supply_sp', 'supply_chilled_water_temperature_setpoint'),
      ('chw_supply_t', 'supply_chilled_water_temperature'),
      ('clg_available', 'cooling_operating_mode_status'),
      ('clg_valve_pct', 'cooling_valve_position_command'),
      ('compressor_run_status', 'compressor_operating_status'),
      ('compressor_status', 'compressor_operating_status'),
      ('condenser_water_return_temperature', 'return_condenser_water_temperature'),
      ('condenser_water_supply_temperature', 'supply_condenser_water_temperature'),
      ('control_loop_enabled', 'operating_mode_status'),
      ('cooling_air_flow_maximum', 'discharge_air_volume_flow_rate_maximum'),
      ('cooling_air_flow_setpoint', 'discharge_air_volume_flow_rate_setpoint'),
      ('cooling_available', 'cooling_operating_mode_status'),
      ('cooling_coil_entering_temp', 'cooling_coil_inlet_air_temperature'),
      ('cooling_coil_entering_temperature', 'cooling_coil_inlet_air_temperature'),
      ('cooling_coil_leaving_temp', 'cooling_coil_outlet_air_temperature'),
      ('cooling_coil_leaving_temperature', 'cooling_coil_outlet_air_temperature'),
      ('cooling_sp', 'zone_cooling_air_temperature_setpoint'),
      ('cooling_temperature_setpoint', 'zone_cooling_air_temperature_setpoint'),
      ('cooling_valve_command', 'cooling_valve_position_command'),
      ('cw_pump_cmd', 'condenser_water_pump_command'),
      ('cw_return_t', 'return_condenser_water_temperature'),
      ('cw_supply_t', 'supply_condenser_water_temperature'),
      ('damper_cmd', 'damper_position_command'),
      ('damper_command', 'damper_position_command'),
      ('damper_pct', 'damper_position'),
      ('discharge_air_damper_position', 'damper_position'),
      ('discharge_air_flow', 'discharge_air_volume_flow_rate'),
      ('discharge_air_volumetric_flow', 'discharge_air_volume_flow_rate'),
      ('duct_static', 'discharge_air_static_pressure'),
      ('duct_static_pressure', 'discharge_air_static_pressure'),
      ('duct_static_pressure_reset_request_count', 'discharge_air_static_pressure_reset_request_count'),
      ('duct_static_pressure_setpoint', 'discharge_air_static_pressure_setpoint'),
      ('duct_static_sp', 'discharge_air_static_pressure_setpoint'),
      ('electric_kw', 'electric_power'),
      ('electric_kwh', 'electric_energy'),
      ('equipment_run_proof', 'operating_status'),
      ('fan_cmd', 'supply_fan_command'),
      ('fan_elec_power', 'supply_fan_electric_power'),
      ('fan_power', 'supply_fan_electric_power'),
      ('fan_status', 'supply_fan_operating_status'),
      ('filter_diff_pressure', 'filter_air_pressure_delta'),
      ('filter_differential_pressure', 'filter_air_pressure_delta'),
      ('filter_dp', 'filter_air_pressure_delta'),
      ('flush_mode_command', 'purge_operating_mode_command'),
      ('freeze_protection_status', 'air_temperature_low_limit_alarm_status'),
      ('heating_coil_entering_temp', 'heating_coil_inlet_air_temperature'),
      ('heating_coil_entering_temperature', 'heating_coil_inlet_air_temperature'),
      ('heating_coil_leaving_temp', 'heating_coil_outlet_air_temperature'),
      ('heating_coil_leaving_temperature', 'heating_coil_outlet_air_temperature'),
      ('heating_sp', 'zone_heating_air_temperature_setpoint'),
      ('heating_temperature_setpoint', 'zone_heating_air_temperature_setpoint'),
      ('heating_valve_command', 'heating_valve_position_command'),
      ('hot_water_return_temperature', 'return_hot_water_temperature'),
      ('hot_water_supply_temperature', 'supply_hot_water_temperature'),
      ('htg_valve_pct', 'heating_valve_position_command'),
      ('hw_reset_request_sum', 'hot_water_reset_request_count'),
      ('hw_return_t', 'return_hot_water_temperature'),
      ('hw_supply_t', 'supply_hot_water_temperature'),
      ('kwh', 'electric_energy'),
      ('loop_enabled', 'operating_mode_status'),
      ('ma_h', 'mixed_air_relative_humidity'),
      ('mat', 'mixed_air_temperature'),
      ('min_flow_sp', 'discharge_air_volume_flow_rate_minimum'),
      ('minimum_airflow_setpoint', 'discharge_air_volume_flow_rate_minimum'),
      ('oa_damper_pct', 'outdoor_air_intake_damper_position_command'),
      ('oa_h', 'outdoor_air_intake_relative_humidity'),
      ('oa_t', 'outdoor_air_intake_temperature'),
      ('occ_mode', 'occupancy_status'),
      ('occupancy_mode', 'occupancy_status'),
      ('outside_air_damper_command', 'outdoor_air_intake_damper_position_command'),
      ('outside_air_humidity', 'outdoor_air_intake_relative_humidity'),
      ('outside_air_relative_humidity', 'outdoor_air_intake_relative_humidity'),
      ('outside_air_temperature', 'outdoor_air_intake_temperature'),
      ('preheat_leave_t', 'preheat_heating_coil_outlet_air_temperature'),
      ('preheat_leaving_air_temperature', 'preheat_heating_coil_outlet_air_temperature'),
      ('pump_run_status', 'pump_operating_status'),
      ('pump_status', 'pump_operating_status'),
      ('ra_h', 'return_air_relative_humidity'),
      ('rat', 'return_air_temperature'),
      ('reheat_valve_command', 'terminal_unit_heating_valve_position_command'),
      ('reheat_valve_pct', 'terminal_unit_heating_valve_position_command'),
      ('reheat_valve_position', 'terminal_unit_heating_valve_position_command'),
      ('return_air_damper_command', 'return_damper_position_command'),
      ('return_air_damper_position', 'return_damper_position'),
      ('return_fan', 'return_fan_command'),
      ('run_proof', 'operating_status'),
      ('run_status', 'operating_status'),
      ('sa_h', 'discharge_air_relative_humidity'),
      ('sat', 'discharge_air_temperature'),
      ('sat_sp', 'discharge_air_temperature_setpoint'),
      ('smoke_alarm_status', 'air_smoke_alarm_status'),
      ('static_reset_request', 'discharge_air_static_pressure_reset_request_count'),
      ('supply_air_relative_humidity', 'discharge_air_relative_humidity'),
      ('supply_fan_power', 'supply_fan_electric_power'),
      ('supply_fan_run_status', 'supply_fan_operating_status'),
      ('terminal_units_total_airflow', 'terminal_unit_discharge_air_total_volume_flow_rate'),
      ('tower_fan_cmd', 'cooling_tower_fan_command'),
      ('utility_electric_energy', 'electric_energy'),
      ('vav_discharge_t', 'terminal_unit_discharge_air_temperature'),
      ('vav_inlet_t', 'terminal_unit_inlet_air_temperature'),
      ('vav_max_cooling_mode_command', 'maximum_cooling_operating_mode_command'),
      ('vav_total_flow', 'terminal_unit_discharge_air_total_volume_flow_rate'),
      ('weather_service_outside_air_dewpoint_temperature', 'weather_service_air_dew_point_temperature'),
      ('weather_service_outside_air_relative_humidity', 'weather_service_air_relative_humidity'),
      ('weather_service_outside_air_temperature', 'weather_service_air_temperature'),
      ('weather_service_outside_air_wetbulb_temperature', 'weather_service_air_wet_bulb_temperature'),
      ('web_oa_dp', 'weather_service_air_dew_point_temperature'),
      ('web_oa_h', 'weather_service_air_relative_humidity'),
      ('web_oa_t', 'weather_service_air_temperature'),
      ('web_wb_t', 'weather_service_air_wet_bulb_temperature'),
      ('zone_air_co2_concentration', 'zone_air_co2'),
      ('zone_air_temp_sp', 'zone_air_temperature_setpoint'),
      ('zone_air_volumetric_flow', 'discharge_air_volume_flow_rate'),
      ('zone_airflow', 'discharge_air_volume_flow_rate'),
      ('zone_airflow_setpoint', 'discharge_air_volume_flow_rate_setpoint'),
      ('zone_airflow_sp', 'discharge_air_volume_flow_rate_setpoint'),
      ('zone_co2', 'zone_air_co2'),
      ('zone_flow', 'discharge_air_volume_flow_rate'),
      ('zone_rh', 'zone_air_relative_humidity'),
      ('zone_t', 'zone_air_temperature')
    ) AS m(old_role, role)
   WHERE p.role = m.old_role;

  UPDATE fdd.rule_result AS r
     SET role = m.role
    FROM (VALUES
      ('ahu_sat', 'air_handling_unit_discharge_air_temperature'),
      ('ahu_test_mode_command', 'test_operating_mode_command'),
      ('boiler_run_status', 'boiler_operating_status'),
      ('boiler_status', 'boiler_operating_status'),
      ('building_ahu_load_satisfied', 'air_handling_unit_load_satisfied_status'),
      ('building_air_handling_unit_load_satisfied', 'air_handling_unit_load_satisfied_status'),
      ('building_zone_load_satisfied', 'zone_load_satisfied_status'),
      ('chilled_water_differential_pressure', 'chilled_water_pressure_delta'),
      ('chilled_water_differential_pressure_setpoint', 'chilled_water_pressure_delta_setpoint'),
      ('chilled_water_flow', 'chilled_water_volume_flow_rate'),
      ('chilled_water_pump_run_status', 'chilled_water_pump_operating_status'),
      ('chilled_water_return_temperature', 'return_chilled_water_temperature'),
      ('chilled_water_supply_temperature', 'supply_chilled_water_temperature'),
      ('chilled_water_supply_temperature_setpoint', 'supply_chilled_water_temperature_setpoint'),
      ('chiller_amps', 'chiller_electric_current'),
      ('chiller_cmd', 'chiller_command'),
      ('chiller_current', 'chiller_electric_current'),
      ('chiller_electric_current_magnitude', 'chiller_electric_current'),
      ('chiller_power', 'chiller_electric_power'),
      ('chiller_run_status', 'chiller_operating_status'),
      ('chiller_status', 'chiller_operating_status'),
      ('chw_dp', 'chilled_water_pressure_delta'),
      ('chw_dp_sp', 'chilled_water_pressure_delta_setpoint'),
      ('chw_flow', 'chilled_water_volume_flow_rate'),
      ('chw_pump_cmd', 'chilled_water_pump_command'),
      ('chw_pump_status', 'chilled_water_pump_operating_status'),
      ('chw_reset_request_sum', 'chilled_water_reset_request_count'),
      ('chw_return_t', 'return_chilled_water_temperature'),
      ('chw_supply_sp', 'supply_chilled_water_temperature_setpoint'),
      ('chw_supply_t', 'supply_chilled_water_temperature'),
      ('clg_available', 'cooling_operating_mode_status'),
      ('clg_valve_pct', 'cooling_valve_position_command'),
      ('compressor_run_status', 'compressor_operating_status'),
      ('compressor_status', 'compressor_operating_status'),
      ('condenser_water_return_temperature', 'return_condenser_water_temperature'),
      ('condenser_water_supply_temperature', 'supply_condenser_water_temperature'),
      ('control_loop_enabled', 'operating_mode_status'),
      ('cooling_air_flow_maximum', 'discharge_air_volume_flow_rate_maximum'),
      ('cooling_air_flow_setpoint', 'discharge_air_volume_flow_rate_setpoint'),
      ('cooling_available', 'cooling_operating_mode_status'),
      ('cooling_coil_entering_temp', 'cooling_coil_inlet_air_temperature'),
      ('cooling_coil_entering_temperature', 'cooling_coil_inlet_air_temperature'),
      ('cooling_coil_leaving_temp', 'cooling_coil_outlet_air_temperature'),
      ('cooling_coil_leaving_temperature', 'cooling_coil_outlet_air_temperature'),
      ('cooling_sp', 'zone_cooling_air_temperature_setpoint'),
      ('cooling_temperature_setpoint', 'zone_cooling_air_temperature_setpoint'),
      ('cooling_valve_command', 'cooling_valve_position_command'),
      ('cw_pump_cmd', 'condenser_water_pump_command'),
      ('cw_return_t', 'return_condenser_water_temperature'),
      ('cw_supply_t', 'supply_condenser_water_temperature'),
      ('damper_cmd', 'damper_position_command'),
      ('damper_command', 'damper_position_command'),
      ('damper_pct', 'damper_position'),
      ('discharge_air_damper_position', 'damper_position'),
      ('discharge_air_flow', 'discharge_air_volume_flow_rate'),
      ('discharge_air_volumetric_flow', 'discharge_air_volume_flow_rate'),
      ('duct_static', 'discharge_air_static_pressure'),
      ('duct_static_pressure', 'discharge_air_static_pressure'),
      ('duct_static_pressure_reset_request_count', 'discharge_air_static_pressure_reset_request_count'),
      ('duct_static_pressure_setpoint', 'discharge_air_static_pressure_setpoint'),
      ('duct_static_sp', 'discharge_air_static_pressure_setpoint'),
      ('electric_kw', 'electric_power'),
      ('electric_kwh', 'electric_energy'),
      ('equipment_run_proof', 'operating_status'),
      ('fan_cmd', 'supply_fan_command'),
      ('fan_elec_power', 'supply_fan_electric_power'),
      ('fan_power', 'supply_fan_electric_power'),
      ('fan_status', 'supply_fan_operating_status'),
      ('filter_diff_pressure', 'filter_air_pressure_delta'),
      ('filter_differential_pressure', 'filter_air_pressure_delta'),
      ('filter_dp', 'filter_air_pressure_delta'),
      ('flush_mode_command', 'purge_operating_mode_command'),
      ('freeze_protection_status', 'air_temperature_low_limit_alarm_status'),
      ('heating_coil_entering_temp', 'heating_coil_inlet_air_temperature'),
      ('heating_coil_entering_temperature', 'heating_coil_inlet_air_temperature'),
      ('heating_coil_leaving_temp', 'heating_coil_outlet_air_temperature'),
      ('heating_coil_leaving_temperature', 'heating_coil_outlet_air_temperature'),
      ('heating_sp', 'zone_heating_air_temperature_setpoint'),
      ('heating_temperature_setpoint', 'zone_heating_air_temperature_setpoint'),
      ('heating_valve_command', 'heating_valve_position_command'),
      ('hot_water_return_temperature', 'return_hot_water_temperature'),
      ('hot_water_supply_temperature', 'supply_hot_water_temperature'),
      ('htg_valve_pct', 'heating_valve_position_command'),
      ('hw_reset_request_sum', 'hot_water_reset_request_count'),
      ('hw_return_t', 'return_hot_water_temperature'),
      ('hw_supply_t', 'supply_hot_water_temperature'),
      ('kwh', 'electric_energy'),
      ('loop_enabled', 'operating_mode_status'),
      ('ma_h', 'mixed_air_relative_humidity'),
      ('mat', 'mixed_air_temperature'),
      ('min_flow_sp', 'discharge_air_volume_flow_rate_minimum'),
      ('minimum_airflow_setpoint', 'discharge_air_volume_flow_rate_minimum'),
      ('oa_damper_pct', 'outdoor_air_intake_damper_position_command'),
      ('oa_h', 'outdoor_air_intake_relative_humidity'),
      ('oa_t', 'outdoor_air_intake_temperature'),
      ('occ_mode', 'occupancy_status'),
      ('occupancy_mode', 'occupancy_status'),
      ('outside_air_damper_command', 'outdoor_air_intake_damper_position_command'),
      ('outside_air_humidity', 'outdoor_air_intake_relative_humidity'),
      ('outside_air_relative_humidity', 'outdoor_air_intake_relative_humidity'),
      ('outside_air_temperature', 'outdoor_air_intake_temperature'),
      ('preheat_leave_t', 'preheat_heating_coil_outlet_air_temperature'),
      ('preheat_leaving_air_temperature', 'preheat_heating_coil_outlet_air_temperature'),
      ('pump_run_status', 'pump_operating_status'),
      ('pump_status', 'pump_operating_status'),
      ('ra_h', 'return_air_relative_humidity'),
      ('rat', 'return_air_temperature'),
      ('reheat_valve_command', 'terminal_unit_heating_valve_position_command'),
      ('reheat_valve_pct', 'terminal_unit_heating_valve_position_command'),
      ('reheat_valve_position', 'terminal_unit_heating_valve_position_command'),
      ('return_air_damper_command', 'return_damper_position_command'),
      ('return_air_damper_position', 'return_damper_position'),
      ('return_fan', 'return_fan_command'),
      ('run_proof', 'operating_status'),
      ('run_status', 'operating_status'),
      ('sa_h', 'discharge_air_relative_humidity'),
      ('sat', 'discharge_air_temperature'),
      ('sat_sp', 'discharge_air_temperature_setpoint'),
      ('smoke_alarm_status', 'air_smoke_alarm_status'),
      ('static_reset_request', 'discharge_air_static_pressure_reset_request_count'),
      ('supply_air_relative_humidity', 'discharge_air_relative_humidity'),
      ('supply_fan_power', 'supply_fan_electric_power'),
      ('supply_fan_run_status', 'supply_fan_operating_status'),
      ('terminal_units_total_airflow', 'terminal_unit_discharge_air_total_volume_flow_rate'),
      ('tower_fan_cmd', 'cooling_tower_fan_command'),
      ('utility_electric_energy', 'electric_energy'),
      ('vav_discharge_t', 'terminal_unit_discharge_air_temperature'),
      ('vav_inlet_t', 'terminal_unit_inlet_air_temperature'),
      ('vav_max_cooling_mode_command', 'maximum_cooling_operating_mode_command'),
      ('vav_total_flow', 'terminal_unit_discharge_air_total_volume_flow_rate'),
      ('weather_service_outside_air_dewpoint_temperature', 'weather_service_air_dew_point_temperature'),
      ('weather_service_outside_air_relative_humidity', 'weather_service_air_relative_humidity'),
      ('weather_service_outside_air_temperature', 'weather_service_air_temperature'),
      ('weather_service_outside_air_wetbulb_temperature', 'weather_service_air_wet_bulb_temperature'),
      ('web_oa_dp', 'weather_service_air_dew_point_temperature'),
      ('web_oa_h', 'weather_service_air_relative_humidity'),
      ('web_oa_t', 'weather_service_air_temperature'),
      ('web_wb_t', 'weather_service_air_wet_bulb_temperature'),
      ('zone_air_co2_concentration', 'zone_air_co2'),
      ('zone_air_temp_sp', 'zone_air_temperature_setpoint'),
      ('zone_air_volumetric_flow', 'discharge_air_volume_flow_rate'),
      ('zone_airflow', 'discharge_air_volume_flow_rate'),
      ('zone_airflow_setpoint', 'discharge_air_volume_flow_rate_setpoint'),
      ('zone_airflow_sp', 'discharge_air_volume_flow_rate_setpoint'),
      ('zone_co2', 'zone_air_co2'),
      ('zone_flow', 'discharge_air_volume_flow_rate'),
      ('zone_rh', 'zone_air_relative_humidity'),
      ('zone_t', 'zone_air_temperature')
    ) AS m(old_role, role)
   WHERE r.role = m.old_role;

  UPDATE fdd.point
     SET si_scale = CASE
           WHEN abs(si_scale - 1.0) < 1e-9 THEN 100
           WHEN abs(si_scale - 0.01) < 1e-9 THEN 1
           ELSE si_scale
         END
   WHERE role = ANY(percent_roles)
     AND (abs(si_scale - 1.0) < 1e-9 OR abs(si_scale - 0.01) < 1e-9);

  UPDATE fdd.rule_config AS c
     SET parameters = (
       SELECT COALESCE(jsonb_object_agg(
         e.key,
         CASE
           WHEN e.key = ANY(percent_keys) AND jsonb_typeof(e.value) = 'number'
             THEN to_jsonb((e.value #>> '{}')::double precision * 100)
           WHEN e.key = 'roles' AND jsonb_typeof(e.value) = 'object' THEN (
             SELECT COALESCE(jsonb_object_agg(COALESCE(m.role, r.key), r.value), '{}'::jsonb)
               FROM jsonb_each(e.value) AS r(key, value)
               LEFT JOIN (VALUES
                 ('ahu_sat', 'air_handling_unit_discharge_air_temperature'),
      ('ahu_test_mode_command', 'test_operating_mode_command'),
      ('boiler_run_status', 'boiler_operating_status'),
      ('boiler_status', 'boiler_operating_status'),
      ('building_ahu_load_satisfied', 'air_handling_unit_load_satisfied_status'),
      ('building_air_handling_unit_load_satisfied', 'air_handling_unit_load_satisfied_status'),
      ('building_zone_load_satisfied', 'zone_load_satisfied_status'),
      ('chilled_water_differential_pressure', 'chilled_water_pressure_delta'),
      ('chilled_water_differential_pressure_setpoint', 'chilled_water_pressure_delta_setpoint'),
      ('chilled_water_flow', 'chilled_water_volume_flow_rate'),
      ('chilled_water_pump_run_status', 'chilled_water_pump_operating_status'),
      ('chilled_water_return_temperature', 'return_chilled_water_temperature'),
      ('chilled_water_supply_temperature', 'supply_chilled_water_temperature'),
      ('chilled_water_supply_temperature_setpoint', 'supply_chilled_water_temperature_setpoint'),
      ('chiller_amps', 'chiller_electric_current'),
      ('chiller_cmd', 'chiller_command'),
      ('chiller_current', 'chiller_electric_current'),
      ('chiller_electric_current_magnitude', 'chiller_electric_current'),
      ('chiller_power', 'chiller_electric_power'),
      ('chiller_run_status', 'chiller_operating_status'),
      ('chiller_status', 'chiller_operating_status'),
      ('chw_dp', 'chilled_water_pressure_delta'),
      ('chw_dp_sp', 'chilled_water_pressure_delta_setpoint'),
      ('chw_flow', 'chilled_water_volume_flow_rate'),
      ('chw_pump_cmd', 'chilled_water_pump_command'),
      ('chw_pump_status', 'chilled_water_pump_operating_status'),
      ('chw_reset_request_sum', 'chilled_water_reset_request_count'),
      ('chw_return_t', 'return_chilled_water_temperature'),
      ('chw_supply_sp', 'supply_chilled_water_temperature_setpoint'),
      ('chw_supply_t', 'supply_chilled_water_temperature'),
      ('clg_available', 'cooling_operating_mode_status'),
      ('clg_valve_pct', 'cooling_valve_position_command'),
      ('compressor_run_status', 'compressor_operating_status'),
      ('compressor_status', 'compressor_operating_status'),
      ('condenser_water_return_temperature', 'return_condenser_water_temperature'),
      ('condenser_water_supply_temperature', 'supply_condenser_water_temperature'),
      ('control_loop_enabled', 'operating_mode_status'),
      ('cooling_air_flow_maximum', 'discharge_air_volume_flow_rate_maximum'),
      ('cooling_air_flow_setpoint', 'discharge_air_volume_flow_rate_setpoint'),
      ('cooling_available', 'cooling_operating_mode_status'),
      ('cooling_coil_entering_temp', 'cooling_coil_inlet_air_temperature'),
      ('cooling_coil_entering_temperature', 'cooling_coil_inlet_air_temperature'),
      ('cooling_coil_leaving_temp', 'cooling_coil_outlet_air_temperature'),
      ('cooling_coil_leaving_temperature', 'cooling_coil_outlet_air_temperature'),
      ('cooling_sp', 'zone_cooling_air_temperature_setpoint'),
      ('cooling_temperature_setpoint', 'zone_cooling_air_temperature_setpoint'),
      ('cooling_valve_command', 'cooling_valve_position_command'),
      ('cw_pump_cmd', 'condenser_water_pump_command'),
      ('cw_return_t', 'return_condenser_water_temperature'),
      ('cw_supply_t', 'supply_condenser_water_temperature'),
      ('damper_cmd', 'damper_position_command'),
      ('damper_command', 'damper_position_command'),
      ('damper_pct', 'damper_position'),
      ('discharge_air_damper_position', 'damper_position'),
      ('discharge_air_flow', 'discharge_air_volume_flow_rate'),
      ('discharge_air_volumetric_flow', 'discharge_air_volume_flow_rate'),
      ('duct_static', 'discharge_air_static_pressure'),
      ('duct_static_pressure', 'discharge_air_static_pressure'),
      ('duct_static_pressure_reset_request_count', 'discharge_air_static_pressure_reset_request_count'),
      ('duct_static_pressure_setpoint', 'discharge_air_static_pressure_setpoint'),
      ('duct_static_sp', 'discharge_air_static_pressure_setpoint'),
      ('electric_kw', 'electric_power'),
      ('electric_kwh', 'electric_energy'),
      ('equipment_run_proof', 'operating_status'),
      ('fan_cmd', 'supply_fan_command'),
      ('fan_elec_power', 'supply_fan_electric_power'),
      ('fan_power', 'supply_fan_electric_power'),
      ('fan_status', 'supply_fan_operating_status'),
      ('filter_diff_pressure', 'filter_air_pressure_delta'),
      ('filter_differential_pressure', 'filter_air_pressure_delta'),
      ('filter_dp', 'filter_air_pressure_delta'),
      ('flush_mode_command', 'purge_operating_mode_command'),
      ('freeze_protection_status', 'air_temperature_low_limit_alarm_status'),
      ('heating_coil_entering_temp', 'heating_coil_inlet_air_temperature'),
      ('heating_coil_entering_temperature', 'heating_coil_inlet_air_temperature'),
      ('heating_coil_leaving_temp', 'heating_coil_outlet_air_temperature'),
      ('heating_coil_leaving_temperature', 'heating_coil_outlet_air_temperature'),
      ('heating_sp', 'zone_heating_air_temperature_setpoint'),
      ('heating_temperature_setpoint', 'zone_heating_air_temperature_setpoint'),
      ('heating_valve_command', 'heating_valve_position_command'),
      ('hot_water_return_temperature', 'return_hot_water_temperature'),
      ('hot_water_supply_temperature', 'supply_hot_water_temperature'),
      ('htg_valve_pct', 'heating_valve_position_command'),
      ('hw_reset_request_sum', 'hot_water_reset_request_count'),
      ('hw_return_t', 'return_hot_water_temperature'),
      ('hw_supply_t', 'supply_hot_water_temperature'),
      ('kwh', 'electric_energy'),
      ('loop_enabled', 'operating_mode_status'),
      ('ma_h', 'mixed_air_relative_humidity'),
      ('mat', 'mixed_air_temperature'),
      ('min_flow_sp', 'discharge_air_volume_flow_rate_minimum'),
      ('minimum_airflow_setpoint', 'discharge_air_volume_flow_rate_minimum'),
      ('oa_damper_pct', 'outdoor_air_intake_damper_position_command'),
      ('oa_h', 'outdoor_air_intake_relative_humidity'),
      ('oa_t', 'outdoor_air_intake_temperature'),
      ('occ_mode', 'occupancy_status'),
      ('occupancy_mode', 'occupancy_status'),
      ('outside_air_damper_command', 'outdoor_air_intake_damper_position_command'),
      ('outside_air_humidity', 'outdoor_air_intake_relative_humidity'),
      ('outside_air_relative_humidity', 'outdoor_air_intake_relative_humidity'),
      ('outside_air_temperature', 'outdoor_air_intake_temperature'),
      ('preheat_leave_t', 'preheat_heating_coil_outlet_air_temperature'),
      ('preheat_leaving_air_temperature', 'preheat_heating_coil_outlet_air_temperature'),
      ('pump_run_status', 'pump_operating_status'),
      ('pump_status', 'pump_operating_status'),
      ('ra_h', 'return_air_relative_humidity'),
      ('rat', 'return_air_temperature'),
      ('reheat_valve_command', 'terminal_unit_heating_valve_position_command'),
      ('reheat_valve_pct', 'terminal_unit_heating_valve_position_command'),
      ('reheat_valve_position', 'terminal_unit_heating_valve_position_command'),
      ('return_air_damper_command', 'return_damper_position_command'),
      ('return_air_damper_position', 'return_damper_position'),
      ('return_fan', 'return_fan_command'),
      ('run_proof', 'operating_status'),
      ('run_status', 'operating_status'),
      ('sa_h', 'discharge_air_relative_humidity'),
      ('sat', 'discharge_air_temperature'),
      ('sat_sp', 'discharge_air_temperature_setpoint'),
      ('smoke_alarm_status', 'air_smoke_alarm_status'),
      ('static_reset_request', 'discharge_air_static_pressure_reset_request_count'),
      ('supply_air_relative_humidity', 'discharge_air_relative_humidity'),
      ('supply_fan_power', 'supply_fan_electric_power'),
      ('supply_fan_run_status', 'supply_fan_operating_status'),
      ('terminal_units_total_airflow', 'terminal_unit_discharge_air_total_volume_flow_rate'),
      ('tower_fan_cmd', 'cooling_tower_fan_command'),
      ('utility_electric_energy', 'electric_energy'),
      ('vav_discharge_t', 'terminal_unit_discharge_air_temperature'),
      ('vav_inlet_t', 'terminal_unit_inlet_air_temperature'),
      ('vav_max_cooling_mode_command', 'maximum_cooling_operating_mode_command'),
      ('vav_total_flow', 'terminal_unit_discharge_air_total_volume_flow_rate'),
      ('weather_service_outside_air_dewpoint_temperature', 'weather_service_air_dew_point_temperature'),
      ('weather_service_outside_air_relative_humidity', 'weather_service_air_relative_humidity'),
      ('weather_service_outside_air_temperature', 'weather_service_air_temperature'),
      ('weather_service_outside_air_wetbulb_temperature', 'weather_service_air_wet_bulb_temperature'),
      ('web_oa_dp', 'weather_service_air_dew_point_temperature'),
      ('web_oa_h', 'weather_service_air_relative_humidity'),
      ('web_oa_t', 'weather_service_air_temperature'),
      ('web_wb_t', 'weather_service_air_wet_bulb_temperature'),
      ('zone_air_co2_concentration', 'zone_air_co2'),
      ('zone_air_temp_sp', 'zone_air_temperature_setpoint'),
      ('zone_air_volumetric_flow', 'discharge_air_volume_flow_rate'),
      ('zone_airflow', 'discharge_air_volume_flow_rate'),
      ('zone_airflow_setpoint', 'discharge_air_volume_flow_rate_setpoint'),
      ('zone_airflow_sp', 'discharge_air_volume_flow_rate_setpoint'),
      ('zone_co2', 'zone_air_co2'),
      ('zone_flow', 'discharge_air_volume_flow_rate'),
      ('zone_rh', 'zone_air_relative_humidity'),
      ('zone_t', 'zone_air_temperature')
               ) AS m(old_role, role) ON m.old_role = r.key
           )
           ELSE e.value
         END
       ), '{}'::jsonb)
       FROM jsonb_each(c.parameters) AS e(key, value)
     )
   WHERE c.parameters <> '{}'::jsonb;

  INSERT INTO fdd.schema_meta (id, core_version) VALUES (1, 5)
  ON CONFLICT (id) DO UPDATE SET core_version = EXCLUDED.core_version;
END $$;

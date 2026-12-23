-- SV-FLATLINE sweep preamble through valid (#2000 control carry) ({{> sv_sweep_flatline_through_valid}}).
rp AS (
  SELECT equipment_id,
    CASE WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COUNT(operating_status) = 0 THEN 1 ELSE 0 END AS no_run_proof
  FROM history
  GROUP BY equipment_id
),
base_proof_raw AS (
  SELECT h.*,
    CASE WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN h.operating_status > 0.05 THEN 1 ELSE 0 END AS energized,
    EXTRACT(EPOCH FROM timestamp_utc) AS history_epoch
  FROM history h
  WHERE timestamp_utc IS NOT NULL
),
base_proof AS (
  SELECT base_proof_raw.*,
    MAX(cooling_valve_position_command) OVER w - MIN(cooling_valve_position_command) OVER w AS cooling_valve_range,
    MAX(heating_valve_position_command) OVER w - MIN(heating_valve_position_command) OVER w AS heating_valve_range,
    MAX(outdoor_air_intake_damper_position_command) OVER w - MIN(outdoor_air_intake_damper_position_command) OVER w AS oa_damper_range,
    MAX(terminal_unit_heating_valve_position_command) OVER w - MIN(terminal_unit_heating_valve_position_command) OVER w AS tu_heating_valve_range,
    MAX(damper_position_command) OVER w - MIN(damper_position_command) OVER w AS damper_command_range
  FROM base_proof_raw
  WINDOW w AS (
    PARTITION BY equipment_id
    ORDER BY history_epoch
    RANGE BETWEEN {{FLATLINE_SECONDS}} PRECEDING AND CURRENT ROW
  )
),
equipment_summary AS (
  SELECT equipment_id,
    MAX(history_epoch) AS observed_end_epoch,
    100.0 * AVG(energized) AS coverage_pct
  FROM base_proof
  GROUP BY equipment_id
),
sensor_series AS (
  SELECT equipment_id, series_id, sensor_role
  FROM sensor_history
  WHERE sensor_role IN ({{ASSESSABLE_ROLES}})
  GROUP BY equipment_id, series_id, sensor_role
),
sample_times AS (
  SELECT DISTINCT equipment_id, timestamp_utc, EXTRACT(EPOCH FROM timestamp_utc) AS epoch_seconds
  FROM sensor_history
  WHERE value IS NOT NULL
    AND sensor_role IN ({{ASSESSABLE_ROLES}})
),
proof_stream AS (
  SELECT equipment_id, timestamp_utc, EXTRACT(EPOCH FROM timestamp_utc) AS epoch_seconds, 0 AS stream_kind,
    energized,
    discharge_air_temperature_setpoint, zone_air_temperature_setpoint, supply_chilled_water_temperature_setpoint,
    cooling_valve_range, heating_valve_range, oa_damper_range, tu_heating_valve_range, damper_command_range
  FROM base_proof
  UNION ALL
  SELECT equipment_id, timestamp_utc, epoch_seconds, 1 AS stream_kind,
    NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL
  FROM sample_times
),
proof_tagged AS (
  SELECT proof_stream.*,
    SUM(CASE WHEN stream_kind = 0 THEN 1 ELSE 0 END)
      OVER (PARTITION BY equipment_id ORDER BY epoch_seconds, stream_kind ROWS UNBOUNDED PRECEDING) AS proof_group
  FROM proof_stream
),
proof_carried AS (
  SELECT proof_tagged.*,
    MAX(CASE WHEN stream_kind = 0 THEN epoch_seconds END) OVER (PARTITION BY equipment_id, proof_group) AS proof_epoch,
    MAX(CASE WHEN stream_kind = 0 THEN energized END) OVER (PARTITION BY equipment_id, proof_group) AS proof_energized,
    MAX(CASE WHEN stream_kind = 0 THEN discharge_air_temperature_setpoint END) OVER (PARTITION BY equipment_id, proof_group) AS asof_sat_sp,
    MAX(CASE WHEN stream_kind = 0 THEN zone_air_temperature_setpoint END) OVER (PARTITION BY equipment_id, proof_group) AS asof_zone_sp,
    MAX(CASE WHEN stream_kind = 0 THEN supply_chilled_water_temperature_setpoint END) OVER (PARTITION BY equipment_id, proof_group) AS asof_chw_sp,
    MAX(CASE WHEN stream_kind = 0 THEN cooling_valve_range END) OVER (PARTITION BY equipment_id, proof_group) AS asof_clg_range,
    MAX(CASE WHEN stream_kind = 0 THEN heating_valve_range END) OVER (PARTITION BY equipment_id, proof_group) AS asof_htg_range,
    MAX(CASE WHEN stream_kind = 0 THEN oa_damper_range END) OVER (PARTITION BY equipment_id, proof_group) AS asof_oa_range,
    MAX(CASE WHEN stream_kind = 0 THEN tu_heating_valve_range END) OVER (PARTITION BY equipment_id, proof_group) AS asof_tu_htg_range,
    MAX(CASE WHEN stream_kind = 0 THEN damper_command_range END) OVER (PARTITION BY equipment_id, proof_group) AS asof_dmp_range
  FROM proof_tagged
),
proof_asof AS (
  SELECT equipment_id, timestamp_utc,
    CASE WHEN proof_epoch IS NOT NULL AND proof_epoch > epoch_seconds - {{MAX_GAP_HOURS}} * 3600.0
      THEN proof_energized ELSE NULL END AS energized,
    CASE WHEN proof_epoch IS NOT NULL AND proof_epoch > epoch_seconds - {{MAX_GAP_HOURS}} * 3600.0
      THEN asof_sat_sp ELSE NULL END AS sat_sp,
    CASE WHEN proof_epoch IS NOT NULL AND proof_epoch > epoch_seconds - {{MAX_GAP_HOURS}} * 3600.0
      THEN asof_zone_sp ELSE NULL END AS zone_sp,
    CASE WHEN proof_epoch IS NOT NULL AND proof_epoch > epoch_seconds - {{MAX_GAP_HOURS}} * 3600.0
      THEN asof_chw_sp ELSE NULL END AS chw_sp,
    CASE WHEN proof_epoch IS NOT NULL AND proof_epoch > epoch_seconds - {{MAX_GAP_HOURS}} * 3600.0
      THEN asof_clg_range ELSE NULL END AS clg_range,
    CASE WHEN proof_epoch IS NOT NULL AND proof_epoch > epoch_seconds - {{MAX_GAP_HOURS}} * 3600.0
      THEN asof_htg_range ELSE NULL END AS htg_range,
    CASE WHEN proof_epoch IS NOT NULL AND proof_epoch > epoch_seconds - {{MAX_GAP_HOURS}} * 3600.0
      THEN asof_oa_range ELSE NULL END AS oa_range,
    CASE WHEN proof_epoch IS NOT NULL AND proof_epoch > epoch_seconds - {{MAX_GAP_HOURS}} * 3600.0
      THEN asof_tu_htg_range ELSE NULL END AS tu_htg_range,
    CASE WHEN proof_epoch IS NOT NULL AND proof_epoch > epoch_seconds - {{MAX_GAP_HOURS}} * 3600.0
      THEN asof_dmp_range ELSE NULL END AS dmp_range
  FROM proof_carried
  WHERE stream_kind <> 0  -- same as = 1 here, but PostgreSQL then expects many rows and hash-joins them
),
sweep_mask AS (
  SELECT sensor_role, unit, MAX(CASE WHEN fdd.sweep_assessable_sql_role(sensor_role, unit) THEN 1 ELSE 0 END) = 1 AS assessable
  FROM (SELECT DISTINCT sensor_role, unit FROM sensor_history WHERE sensor_role IN ({{ASSESSABLE_ROLES}})) pairs
  GROUP BY sensor_role, unit
),
sensor_rows AS (
  SELECT s.equipment_id, s.series_id, s.sensor_role, s.timestamp_utc,
    CASE WHEN hs.observed_end_epoch IS NULL OR MAX(EXTRACT(EPOCH FROM s.timestamp_utc)) OVER (PARTITION BY s.equipment_id) > hs.observed_end_epoch
      THEN MAX(EXTRACT(EPOCH FROM s.timestamp_utc)) OVER (PARTITION BY s.equipment_id) ELSE hs.observed_end_epoch END AS observed_end_epoch,
    COALESCE(pa.energized, CASE WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 ELSE 0 END) AS energized,
    COALESCE(hs.coverage_pct, 100.0) AS coverage_pct,
    EXTRACT(EPOCH FROM s.timestamp_utc) AS epoch_seconds,
    CASE WHEN m.assessable THEN CAST(s.value AS DOUBLE PRECISION) ELSE NULL END AS value,
    CASE s.sensor_role
      WHEN 'discharge_air_temperature' THEN pa.sat_sp
      WHEN 'zone_air_temperature' THEN pa.zone_sp
      WHEN 'supply_chilled_water_temperature' THEN pa.chw_sp
      ELSE NULL
    END AS control_sp,
    CASE s.sensor_role
      WHEN 'discharge_air_temperature' THEN CASE
        WHEN (pa.clg_range IS NOT NULL AND pa.clg_range >= {{ACTUATOR_MOVE}})
          OR (pa.htg_range IS NOT NULL AND pa.htg_range >= {{ACTUATOR_MOVE}})
          OR (pa.oa_range IS NOT NULL AND pa.oa_range >= {{ACTUATOR_MOVE}})
        THEN 1 ELSE 0 END
      WHEN 'zone_air_temperature' THEN CASE
        WHEN (pa.tu_htg_range IS NOT NULL AND pa.tu_htg_range >= {{ACTUATOR_MOVE}})
          OR (pa.dmp_range IS NOT NULL AND pa.dmp_range >= {{ACTUATOR_MOVE}})
        THEN 1 ELSE 0 END
      WHEN 'supply_chilled_water_temperature' THEN CASE
        WHEN pa.clg_range IS NOT NULL AND pa.clg_range >= {{ACTUATOR_MOVE}}
        THEN 1 ELSE 0 END
      ELSE 0
    END AS actuator_moved
  FROM sensor_history s
  LEFT JOIN sweep_mask m
    ON m.sensor_role IS NOT DISTINCT FROM s.sensor_role AND m.unit IS NOT DISTINCT FROM s.unit
  LEFT JOIN equipment_summary hs
    ON hs.equipment_id = s.equipment_id
  LEFT JOIN proof_asof pa
    ON pa.equipment_id = s.equipment_id AND pa.timestamp_utc = s.timestamp_utc
  WHERE s.value IS NOT NULL
    AND s.sensor_role IN ({{ASSESSABLE_ROLES}})
),
prior AS (
  SELECT sensor_rows.*,
    LAG(value) OVER (PARTITION BY equipment_id, series_id ORDER BY epoch_seconds) AS previous_value,
    COALESCE(LEAD(epoch_seconds) OVER (PARTITION BY equipment_id, series_id ORDER BY epoch_seconds), observed_end_epoch) AS next_epoch,
    LAG(epoch_seconds) OVER (PARTITION BY equipment_id, series_id ORDER BY epoch_seconds) AS previous_epoch
  FROM sensor_rows
),
prior_groups AS (
  SELECT prior.*,
    SUM(CASE WHEN value IS NULL OR previous_value IS NULL OR previous_epoch IS NULL OR epoch_seconds - previous_epoch > {{MAX_SILENCE_SECONDS}} THEN 1 ELSE 0 END)
      OVER (PARTITION BY equipment_id, series_id ORDER BY epoch_seconds ROWS UNBOUNDED PRECEDING) AS data_segment
  FROM prior
),
valid AS (
  SELECT * FROM prior_groups WHERE value IS NOT NULL
)

-- SV-FLATLINE: sensor stuck / flatline.
-- A series is a flatline while its elapsed-time trailing window of FLATLINE_HOURS has
-- (max - min) <= the per-role flat_tol (temperature roles follow FLATLINE_TOL; humidity uses its own),
-- the run proof is on, and the window is long enough. Confirm is CONFIRM_SECONDS of held time.
--
-- Control-context exemption (#2000): for mapped roles (discharge / zone / CHW supply air or water
-- temperature), a flat window is NOT a fault when both hold for the whole window:
--   1) the mapped setpoint is bound and |sensor - sp| <= TRACK_TOL on every sample in the window;
--   2) at least one mapped actuator is bound and its own-timeline range over FLATLINE_SECONDS is
--      >= ACTUATOR_MOVE (PERCENT). Actuator movement is measured on wide history (not only at
--      sparse sensor sample times), then carried as-of to each sensor row.
-- Unbound setpoint or actuators never exempt (conservative: tracking alone cannot tell a stuck
-- sensor sitting at setpoint from a healthy loop). Roles outside the map keep the span-only test.
-- flat_tol remains the orthogonal span / resolution band.
WITH rp AS (
  -- Run proof (#1608): the input role operating_status is resolved from the model (own status, own command, feeding equipment).
  -- With the gate on and no proof bound at all, the equipment is SKIPPED: fault_hours NULL, covered_hours 0.
  SELECT equipment_id,
    CASE WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COUNT(operating_status) = 0 THEN 1 ELSE 0 END AS no_run_proof
  FROM history
  GROUP BY equipment_id
),
base_proof_raw AS (
  SELECT h.*,
    CASE WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN h.operating_status > 0.05 THEN 1 ELSE 0 END AS energized,
    -- Precomputed epoch so RANGE windows ORDER BY a column (DuckDB rejects EXTRACT in the ORDER BY of a
    -- numeric RANGE). timestamp_utc IS NOT NULL so history_epoch is never NULL (portability NOT_NULL_ORDER_KEYS).
    EXTRACT(EPOCH FROM timestamp_utc) AS history_epoch
  FROM history h
  WHERE timestamp_utc IS NOT NULL
),
base_proof AS (
  SELECT base_proof_raw.*,
    -- Actuator ranges on the actuator's own timeline (#2000 / Grok design): MIN/MAX ignore NULL, so an
    -- unbound column yields a NULL range and never counts as movement.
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
base_history AS (
  SELECT base_proof.*,
    MAX(history_epoch) OVER (PARTITION BY equipment_id) AS observed_end_epoch,
    100.0 * AVG(energized) OVER (PARTITION BY equipment_id) AS coverage_pct
  FROM base_proof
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
-- #1631: bounded as-of proof per (equipment, sample time) with window functions (no correlated subquery, so it scales on
-- PostgreSQL / TimescaleDB): proof rows and the distinct sample times of one equipment are interleaved in time order
-- (a proof row sorts before a sample at the same instant); a running count of proof rows tags every sample with the
-- latest proof row at or before it; that row's proof is used when it is less than MAX_GAP_HOURS older than the sample.
-- #2000: the same carry brings the setpoint and actuator-range columns from that history row.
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
  WHERE stream_kind = 1
),
-- The sweep mask is computed once per (role, unit) pair: the per-row helper was the sweep's main cost. The
-- MAX(CASE ...) / GROUP BY (portable, no BOOL_OR) keeps the planner from pushing the helper back down to every sensor_history row.
sweep_mask AS (
  SELECT sensor_role, unit, MAX(CASE WHEN fdd.sweep_assessable_sql_role(sensor_role, unit) THEN 1 ELSE 0 END) = 1 AS assessable
  FROM (SELECT DISTINCT sensor_role, unit FROM sensor_history WHERE sensor_role IN ({{ASSESSABLE_ROLES}})) pairs
  GROUP BY sensor_role, unit
),
sensor_rows AS (
  SELECT s.equipment_id, s.series_id, s.sensor_role, s.timestamp_utc,
    CASE WHEN hs.observed_end_epoch IS NULL OR MAX(EXTRACT(EPOCH FROM s.timestamp_utc)) OVER (PARTITION BY s.equipment_id) > hs.observed_end_epoch
      THEN MAX(EXTRACT(EPOCH FROM s.timestamp_utc)) OVER (PARTITION BY s.equipment_id) ELSE hs.observed_end_epoch END AS observed_end_epoch,
    -- #1631: the proof of a sample is the latest proof row at or before it, held for at most MAX_GAP_HOURS (proof_asof).
    -- No such row (or a NULL proof) is UNKNOWN: it cannot create a fault. With the gate off every sample is eligible.
    COALESCE(pa.energized, CASE WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 ELSE 0 END) AS energized,
    COALESCE(hs.coverage_pct, 100.0) AS coverage_pct,
    EXTRACT(EPOCH FROM s.timestamp_utc) AS epoch_seconds,
    CASE WHEN m.assessable THEN CAST(s.value AS DOUBLE PRECISION) ELSE NULL END AS value,
    -- Mapped setpoint for this sensor role (NULL = unbound / unmapped).
    CASE s.sensor_role
      WHEN 'discharge_air_temperature' THEN pa.sat_sp
      WHEN 'zone_air_temperature' THEN pa.zone_sp
      WHEN 'supply_chilled_water_temperature' THEN pa.chw_sp
      ELSE NULL
    END AS control_sp,
    -- Mapped actuator moved on its own timeline (PERCENT range >= ACTUATOR_MOVE).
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
),
windowed AS (
  SELECT valid.*,
    MIN(epoch_seconds) OVER (PARTITION BY equipment_id, series_id ORDER BY epoch_seconds RANGE BETWEEN {{FLATLINE_SECONDS}} PRECEDING AND CURRENT ROW) AS window_first_epoch,
    MIN(value) OVER (PARTITION BY equipment_id, series_id ORDER BY epoch_seconds RANGE BETWEEN {{FLATLINE_SECONDS}} PRECEDING AND CURRENT ROW) AS window_min,
    MAX(value) OVER (PARTITION BY equipment_id, series_id ORDER BY epoch_seconds RANGE BETWEEN {{FLATLINE_SECONDS}} PRECEDING AND CURRENT ROW) AS window_max,
    FIRST_VALUE(previous_value) OVER (PARTITION BY equipment_id, series_id ORDER BY epoch_seconds RANGE BETWEEN {{FLATLINE_SECONDS}} PRECEDING AND CURRENT ROW) AS window_first_prev_value,
    FIRST_VALUE(previous_epoch) OVER (PARTITION BY equipment_id, series_id ORDER BY epoch_seconds RANGE BETWEEN {{FLATLINE_SECONDS}} PRECEDING AND CURRENT ROW) AS window_first_prev_epoch,
    -- Tracking error over the same elapsed window (#2000): NULL setpoint anywhere in the window blocks exemption.
    MAX(CASE WHEN control_sp IS NULL THEN 1 ELSE 0 END)
      OVER (PARTITION BY equipment_id, series_id ORDER BY epoch_seconds RANGE BETWEEN {{FLATLINE_SECONDS}} PRECEDING AND CURRENT ROW) AS window_sp_missing,
    MAX(CASE WHEN control_sp IS NULL THEN NULL ELSE ABS(value - control_sp) END)
      OVER (PARTITION BY equipment_id, series_id ORDER BY epoch_seconds RANGE BETWEEN {{FLATLINE_SECONDS}} PRECEDING AND CURRENT ROW) AS window_track_err
  FROM valid
),
segments0 AS (
  SELECT windowed.*,
    MIN(epoch_seconds) OVER (PARTITION BY equipment_id, series_id, data_segment) AS segment_start_epoch
  FROM windowed
),
elapsed_window AS (
  SELECT segments0.*,
    CASE WHEN window_first_epoch > epoch_seconds - {{FLATLINE_SECONDS}}
           AND window_first_prev_epoch <= epoch_seconds - {{FLATLINE_SECONDS}}
           AND window_first_prev_epoch >= segment_start_epoch
           AND window_first_prev_value < window_min
         THEN window_first_prev_value ELSE window_min END AS elapsed_window_min,
    CASE WHEN window_first_epoch > epoch_seconds - {{FLATLINE_SECONDS}}
           AND window_first_prev_epoch <= epoch_seconds - {{FLATLINE_SECONDS}}
           AND window_first_prev_epoch >= segment_start_epoch
           AND window_first_prev_value > window_max
         THEN window_first_prev_value ELSE window_max END AS elapsed_window_max
  FROM segments0
),
signals AS (
  SELECT elapsed_window.*,
    CASE WHEN next_epoch IS NULL OR next_epoch <= epoch_seconds THEN 0.0
         ELSE next_epoch - epoch_seconds END AS dt_seconds,
    CAST(CASE
      WHEN (segment_start_epoch <= epoch_seconds - {{FLATLINE_SECONDS}})
       AND (elapsed_window_max - elapsed_window_min <= {{SV_FLATLINE_TOL}})
       AND energized = 1
       AND NOT (
         -- In-control exemption (#2000): mapped role, SP bound for the whole window, tracking within
         -- TRACK_TOL, and at least one mapped actuator moved on its own timeline (as-of range at this row).
         window_sp_missing = 0
         AND window_track_err IS NOT NULL
         AND window_track_err <= {{TRACK_TOL}}
         AND actuator_moved = 1
       )
      THEN 1 ELSE 0 END AS INT) AS raw_fault
  FROM elapsed_window
),
segments AS (
  SELECT signals.*,
    CASE WHEN dt_seconds <= 0 THEN 0.0
         WHEN dt_seconds < {{MAX_SILENCE_SECONDS}} THEN dt_seconds
         ELSE {{MAX_SILENCE_SECONDS}} END AS normal_seconds,
    CASE WHEN dt_seconds > {{MAX_SILENCE_SECONDS}}
         THEN dt_seconds - {{MAX_SILENCE_SECONDS}} ELSE 0.0 END AS silence_seconds
  FROM signals
),
lagged AS (
  SELECT segments.*,
    COALESCE(LAG(raw_fault) OVER (PARTITION BY equipment_id, series_id ORDER BY epoch_seconds), 0) AS previous_raw_fault
  FROM segments
),
streak_groups AS (
  SELECT segments.*,
    SUM(CASE WHEN (raw_fault = 1 AND previous_raw_fault = 0) OR raw_fault = 0
             THEN 1 ELSE 0 END) OVER (
      PARTITION BY equipment_id, series_id, data_segment ORDER BY epoch_seconds ROWS UNBOUNDED PRECEDING
    ) AS streak_group
  FROM lagged segments
),
streaks AS (
  SELECT streak_groups.*,
    SUM(CASE WHEN raw_fault = 1 THEN normal_seconds ELSE 0.0 END) OVER (
      PARTITION BY equipment_id, series_id, data_segment, streak_group
      ORDER BY epoch_seconds ROWS UNBOUNDED PRECEDING
    ) AS fault_streak_seconds
  FROM streak_groups
),
confirmed_rows AS (
  SELECT streaks.*,
    CASE WHEN raw_fault = 1 AND fault_streak_seconds >= {{CONFIRM_SECONDS}} THEN 1 ELSE 0 END AS normal_confirmed
  FROM streaks
),
final AS (
  -- #1673: time beyond MAX_SILENCE_SECONDS of a gap is unknown here (not covered, not a fault); SV-STALE scores gaps.
  SELECT equipment_id, series_id, sensor_role, epoch_seconds AS segment_epoch,
    normal_confirmed AS confirmed, normal_seconds AS held_seconds
  FROM confirmed_rows WHERE normal_seconds > 0
),
scored AS (
  SELECT equipment_id, series_id, sensor_role,
    SUM(CASE WHEN confirmed = 1 THEN held_seconds ELSE 0.0 END) / 3600.0 AS fault_hours,
    SUM(held_seconds) / 3600.0 AS covered_hours
  FROM final
  GROUP BY equipment_id, series_id, sensor_role
)
SELECT ss.equipment_id, ss.series_id, ss.sensor_role,
  CASE WHEN COALESCE((SELECT rpx.no_run_proof FROM rp rpx WHERE rpx.equipment_id = ss.equipment_id), CASE WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 THEN 1 ELSE 0 END) = 1 THEN NULL ELSE CASE WHEN COALESCE(scored.covered_hours, 0.0) > 0 THEN COALESCE(scored.fault_hours, 0.0) ELSE NULL END END AS fault_hours,
  CASE WHEN COALESCE((SELECT rpx.no_run_proof FROM rp rpx WHERE rpx.equipment_id = ss.equipment_id), CASE WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 THEN 1 ELSE 0 END) = 1 THEN 0.0 ELSE COALESCE(scored.covered_hours, 0.0) END AS covered_hours
FROM sensor_series ss
LEFT JOIN scored USING (equipment_id, series_id, sensor_role)
ORDER BY ss.equipment_id, ss.series_id;

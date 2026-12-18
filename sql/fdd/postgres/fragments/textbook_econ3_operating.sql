-- Operating chain ({> textbook_econ3_operating}).
rp AS (
  -- Run proof (#1608): the input role operating_status is resolved from the model (own status, own command, feeding equipment).
  -- With the gate on and no proof bound at all, the equipment is SKIPPED: fault_hours NULL, covered_hours 0.
  -- Likewise with no supply-fan status and no supply-fan command bound at all (#1916): the fan state is unknown, never assumed on.
  SELECT equipment_id,
    CASE WHEN ({{REQUIRE_RUN_PROOF}} >= 0.5 AND COUNT(operating_status) = 0)
           OR COUNT(supply_fan_operating_status) + COUNT(supply_fan_command) = 0 THEN 1 ELSE 0 END AS no_run_proof
  FROM history
  GROUP BY equipment_id
),
wx_oa_points AS (
  SELECT timestamp_utc AS ref_ts, MAX(weather_service_air_temperature) AS ref_val
  FROM weather
  WHERE weather_service_air_temperature IS NOT NULL
  GROUP BY timestamp_utc
),
wx_oa_pos AS (
  SELECT timestamp_utc, asof_kind,
    MAX(CASE WHEN asof_kind = 0 THEN timestamp_utc END)
      OVER (ORDER BY timestamp_utc, asof_kind ROWS UNBOUNDED PRECEDING) AS ref_ts
  FROM (
    SELECT ref_ts AS timestamp_utc, 0 AS asof_kind FROM wx_oa_points
    UNION ALL
    SELECT DISTINCT timestamp_utc, 1 AS asof_kind FROM history
  ) wx_oa_times
),
wx_oa_asof AS (
  SELECT p.timestamp_utc, w.ref_ts, w.ref_val
  FROM wx_oa_pos p
  JOIN wx_oa_points w ON w.ref_ts = p.ref_ts
  WHERE p.asof_kind = 1
),
wx_web_oa_dp_points AS (
  SELECT timestamp_utc AS ref_ts, MAX(weather_service_air_dew_point_temperature) AS ref_val
  FROM weather
  WHERE weather_service_air_dew_point_temperature IS NOT NULL
  GROUP BY timestamp_utc
),
h AS (
  SELECT operating_status, h.equipment_id, h.timestamp_utc,
    CASE
  WHEN h.weather_service_air_temperature IS NOT NULL THEN h.weather_service_air_temperature
  WHEN EXTRACT(EPOCH FROM (h.timestamp_utc - wx_oa.ref_ts)) <= {{WEB_ASOF_BOUND_SECONDS}} THEN wx_oa.ref_val
END AS weather_service_air_temperature,
    CASE
  WHEN h.weather_service_air_temperature IS NOT NULL THEN h.weather_service_air_dew_point_temperature
  WHEN EXTRACT(EPOCH FROM (h.timestamp_utc - wx_oa.ref_ts)) <= {{WEB_ASOF_BOUND_SECONDS}} THEN wx_dp.ref_val
END AS weather_service_air_dew_point_temperature,
    h.outdoor_air_intake_damper_position_command AS oa_d,
    h.cooling_valve_position_command AS clg,
    h.supply_fan_command, h.supply_fan_operating_status,
    CASE
  WHEN supply_fan_operating_status IS NOT NULL THEN CASE WHEN supply_fan_operating_status > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
  WHEN supply_fan_command IS NOT NULL THEN CASE WHEN supply_fan_command > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
  ELSE NULL
END AS fan_on
  FROM history h
  LEFT JOIN wx_oa_asof wx_oa ON wx_oa.timestamp_utc = h.timestamp_utc
  LEFT JOIN wx_web_oa_dp_points wx_dp ON wx_dp.ref_ts = wx_oa.ref_ts
),
started AS (
  SELECT
    *,
    CASE
      WHEN MIN(COALESCE(fan_on, 0)) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc
             ROWS BETWEEN {{STARTUP_DELAY_ROWS_PRECEDING}} PRECEDING AND CURRENT ROW) = 1
       AND COUNT(*) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc
             ROWS BETWEEN {{STARTUP_DELAY_ROWS_PRECEDING}} PRECEDING AND CURRENT ROW) > {{STARTUP_DELAY_ROWS_PRECEDING}}
      THEN 1 ELSE 0
    END AS startup_ok
  FROM h
)

-- Operating chain ({> textbook_econ6_operating}).
h AS (
  SELECT h.equipment_id, h.timestamp_utc, h.operating_status,
    h.outdoor_air_intake_damper_position_command AS oa_d,
    CASE WHEN h.weather_service_air_temperature IS NOT NULL THEN h.weather_service_air_temperature
         WHEN EXTRACT(EPOCH FROM (h.timestamp_utc - wx_oa.ref_ts)) <= {{WEB_ASOF_BOUND_SECONDS}} THEN wx_oa.ref_val END AS weather_service_air_temperature,
    CASE WHEN h.supply_fan_operating_status IS NOT NULL THEN CASE WHEN h.supply_fan_operating_status > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
         WHEN h.supply_fan_command IS NOT NULL THEN CASE WHEN h.supply_fan_command > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
         ELSE NULL END AS fan_on
  FROM history h
  LEFT JOIN wx_oa_asof wx_oa ON wx_oa.timestamp_utc = h.timestamp_utc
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

-- HW-OAT web dry bulb as-of and proof inputs ({{> hw_oat_weather_chain}}).
wx_web_oa_t AS (
  SELECT timestamp_utc AS ref_ts, ref_val
  FROM (
    SELECT timestamp_utc, MAX(weather_service_air_temperature) AS ref_val
    FROM weather
    WHERE weather_service_air_temperature IS NOT NULL
    GROUP BY timestamp_utc
  ) wx_web_oa_t_points
),
wx_web_oa_t_pos AS (
  SELECT timestamp_utc, asof_kind, MAX(CASE WHEN asof_kind = 0 THEN timestamp_utc END) OVER (ORDER BY timestamp_utc, asof_kind ROWS UNBOUNDED PRECEDING) AS ref_ts
  FROM (
    SELECT ref_ts AS timestamp_utc, 0 AS asof_kind FROM wx_web_oa_t
    UNION ALL
    SELECT DISTINCT timestamp_utc, 1 AS asof_kind FROM history
  ) wx_web_oa_t_times
),
wx_web_oa_t_asof AS (
  SELECT p.timestamp_utc, w.ref_ts, w.ref_val
  FROM wx_web_oa_t_pos p
  JOIN wx_web_oa_t w ON w.ref_ts = p.ref_ts
  WHERE p.asof_kind = 1
),
h AS (
  SELECT
    h.equipment_id,
    h.timestamp_utc,
    COALESCE(h.weather_service_air_temperature,
      CASE WHEN EXTRACT(EPOCH FROM (h.timestamp_utc - wx_web_oa_t.ref_ts)) <= {{WEB_ASOF_BOUND_SECONDS}} THEN wx_web_oa_t.ref_val END) AS weather_service_air_temperature,
    h.pump_operating_status,
    h.supply_hot_water_temperature
  FROM history h
  LEFT JOIN wx_web_oa_t_asof wx_web_oa_t
    ON wx_web_oa_t.timestamp_utc = h.timestamp_utc
),
inputs AS (
  SELECT equipment_id,
    CASE
      WHEN COUNT(weather_service_air_temperature) = 0 THEN 'no_outdoor_air'
      WHEN COUNT(pump_operating_status) + COUNT(supply_hot_water_temperature) = 0 THEN 'no_proof'
      ELSE 'assessed'
    END AS assessment
  FROM h
  GROUP BY equipment_id
)

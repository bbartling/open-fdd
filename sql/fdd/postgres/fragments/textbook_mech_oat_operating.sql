-- Operating chain ({> textbook_mech_oat_operating}).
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
h AS (
  SELECT h.equipment_id, h.timestamp_utc,
    COALESCE(h.weather_service_air_temperature,
  CASE WHEN EXTRACT(EPOCH FROM (h.timestamp_utc - wx_oa.ref_ts)) <= {{WEB_ASOF_BOUND_SECONDS}} THEN wx_oa.ref_val END) AS weather_service_air_temperature,
    CASE WHEN h.compressor_operating_status IS NULL THEN NULL WHEN h.compressor_operating_status > 0.05 THEN 1 ELSE 0 END AS c1,
CASE WHEN h.chiller_operating_status IS NULL THEN NULL WHEN h.chiller_operating_status > 0.05 THEN 1 ELSE 0 END AS c2,
CASE WHEN h.chiller_electric_current IS NULL THEN NULL WHEN h.chiller_electric_current > {{MECH_AMPS_MIN}} THEN 1 ELSE 0 END AS c3,
CASE WHEN h.chiller_electric_power IS NULL THEN NULL WHEN h.chiller_electric_power > {{MECH_POWER_KW_MIN}} THEN 1 ELSE 0 END AS c4
  FROM history h
  LEFT JOIN wx_oa_asof wx_oa ON wx_oa.timestamp_utc = h.timestamp_utc
),
proof_pick AS (
  SELECT equipment_id,
    CASE
      WHEN MAX(c1) = 1 THEN 1 WHEN MAX(c2) = 1 THEN 2 WHEN MAX(c3) = 1 THEN 3 WHEN MAX(c4) = 1 THEN 4
      WHEN COUNT(c1) > 0 THEN 1 WHEN COUNT(c2) > 0 THEN 2 WHEN COUNT(c3) > 0 THEN 3 WHEN COUNT(c4) > 0 THEN 4
      ELSE 0
    END AS proof_kind
  FROM h
  GROUP BY equipment_id
)

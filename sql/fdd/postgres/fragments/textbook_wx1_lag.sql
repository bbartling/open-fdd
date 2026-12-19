-- WX-1 prior-sample OAT and gap ({{> textbook_wx1_lag}}).
h AS (
  SELECT
    equipment_id,
    timestamp_utc,
    outdoor_air_intake_temperature,
    LAG(outdoor_air_intake_temperature) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc) AS prev_oa_t,
    EXTRACT(EPOCH FROM (
      timestamp_utc - LAG(timestamp_utc) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc)
    )) AS back_dt_seconds
  FROM history
)

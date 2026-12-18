-- GENERATED COPY of sql/analytics/fragments/mv_change_point_daily_p4.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
thresholded AS (
  SELECT point_key, equipment_id, role, day_ms, avg_val, n, prev_avg,
         ABS(avg_val - prev_avg) AS abs_delta,
         CASE WHEN role IN ('outdoor_air_intake_temperature', 'weather_service_air_temperature', 'discharge_air_temperature', 'zone_air_temperature')
              THEN CASE WHEN ABS(prev_avg - (-17.77777777777778)) * 0.25 > 0.5555555555555556
                        THEN ABS(prev_avg - (-17.77777777777778)) * 0.25 ELSE 0.5555555555555556 END
              ELSE CASE WHEN ABS(prev_avg) * 0.25 > 1.0 THEN ABS(prev_avg) * 0.25 ELSE 1.0 END
         END AS required_delta
  FROM ranked
  WHERE prev_avg IS NOT NULL
)

-- SV-STALE stale-time scoring ({{> textbook_sv_stale_scored}}). Needs expected and intervals.
final AS (
  SELECT equipment_id, series_id, sensor_role, epoch_seconds AS segment_epoch, 0 AS confirmed,
    CASE WHEN dt_seconds > {{STALE_AFTER_SECONDS}} THEN {{STALE_AFTER_SECONDS}} ELSE dt_seconds END AS held_seconds
  FROM intervals
  UNION ALL
  SELECT equipment_id, series_id, sensor_role, epoch_seconds + {{STALE_AFTER_SECONDS}} AS segment_epoch, 1 AS confirmed,
    dt_seconds - {{STALE_AFTER_SECONDS}} AS held_seconds
  FROM intervals
  WHERE dt_seconds > {{STALE_AFTER_SECONDS}}
),
scored AS (
  SELECT equipment_id, series_id, sensor_role,
    SUM(CASE WHEN confirmed = 1 THEN held_seconds ELSE 0.0 END) / 3600.0 AS fault_hours,
    SUM(held_seconds) / 3600.0 AS covered_hours
  FROM final
  GROUP BY equipment_id, series_id, sensor_role
)

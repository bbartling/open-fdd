-- SV-STALE: stale when no valid sample for longer than stale_after_hours.
-- sweep_series lists fetched series; NULL readings do not close the gap.
WITH {{> textbook_sv_stale_plumbing}},
final AS (
  SELECT equipment_id, series_id, sensor_role, epoch_seconds AS segment_epoch, 0 AS confirmed,
    CASE WHEN dt_seconds > {{STALE_AFTER_SECONDS}} THEN {{STALE_AFTER_SECONDS}} ELSE dt_seconds END AS held_seconds FROM intervals
  UNION ALL
  SELECT equipment_id, series_id, sensor_role, epoch_seconds + {{STALE_AFTER_SECONDS}}, 1,
    dt_seconds - {{STALE_AFTER_SECONDS}} FROM intervals WHERE dt_seconds > {{STALE_AFTER_SECONDS}}
),
scored AS (
  SELECT equipment_id, series_id, sensor_role,
    SUM(CASE WHEN confirmed = 1 THEN held_seconds ELSE 0.0 END) / 3600.0 AS fault_hours,
    SUM(held_seconds) / 3600.0 AS covered_hours FROM final GROUP BY equipment_id, series_id, sensor_role
)
SELECT e.equipment_id, e.series_id, e.sensor_role,
  CASE WHEN COALESCE(scored.covered_hours, 0.0) > 0 THEN COALESCE(scored.fault_hours, 0.0) ELSE NULL END AS fault_hours,
  COALESCE(scored.covered_hours, 0.0) AS covered_hours
FROM expected e LEFT JOIN scored USING (equipment_id, series_id, sensor_role)
ORDER BY e.equipment_id, e.series_id;

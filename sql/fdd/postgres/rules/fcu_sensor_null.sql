-- FCU-SENSOR-NULL: zone sensor predominantly null
WITH {{> textbook_fcu_sensor_null_plumbing}}
SELECT
  equipment_id,
  CASE
    WHEN eligible_seconds > 0.0
     AND 100.0 * null_seconds / eligible_seconds >= {{NULL_FRACTION}}
    THEN null_seconds / 3600.0
    ELSE 0.0
  END AS fault_hours,
  eligible_seconds / 3600.0 AS covered_hours,
  CASE
    WHEN eligible_seconds > 0.0
     AND 100.0 * null_seconds / eligible_seconds >= {{NULL_FRACTION}}
    THEN 100.0 * null_seconds / eligible_seconds
    ELSE 0.0
  END AS fault_pct
FROM coverage;

-- ZONE-TEMP-SP output aggregation ({{> output_zone_temp_known}}).
final AS (
  SELECT
    equipment_id,
    held_seconds,
    temp_known,
    timestamp_utc,
    CASE WHEN raw_fault = 1 AND streak_elapsed >= {{CONFIRM_SECONDS}} THEN 1 ELSE 0 END AS confirmed
  FROM ranked
)
SELECT
  f.equipment_id,
  CASE WHEN MAX(COALESCE(sk.skip_equipment, 0)) = 1 THEN NULL
       WHEN SUM(f.temp_known) = 0 THEN NULL
       ELSE SUM(CASE WHEN f.confirmed = 1 THEN f.held_seconds ELSE 0.0 END) / 3600.0 END AS fault_hours,
  CASE WHEN MAX(COALESCE(sk.skip_equipment, 0)) = 1 THEN 0.0
       ELSE SUM(CASE WHEN f.temp_known = 1 THEN f.held_seconds ELSE 0.0 END) / 3600.0 END AS covered_hours,
  CASE WHEN MAX(COALESCE(sk.skip_equipment, 0)) = 1 THEN NULL
       ELSE 100.0 * SUM(CASE WHEN f.confirmed = 1 THEN f.held_seconds ELSE 0.0 END)
         / NULLIF(SUM(CASE WHEN f.temp_known = 1 THEN f.held_seconds ELSE 0.0 END), 0.0) END AS fault_pct
FROM final f
LEFT JOIN skip sk ON f.equipment_id = sk.equipment_id
GROUP BY f.equipment_id;

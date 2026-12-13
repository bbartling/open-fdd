-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- Inputs must be scoped to one tenant/site and cadence; see README.md.
-- zone_co2_hi.sql: ZONE-CO2-HI, zone CO2 above a common indicator level while occupied (confirm window).
-- ASHRAE 62.1 practice: about 1000 ppm is a widely used indicator of under-ventilation; it is not a 62.1 limit.
-- Occupancy is VAV-1's: with no non-null occupancy_status for the equipment (no modeled occupancy, no calendar) the zone
-- is NOT_ASSESSED_NO_OCCUPANCY: raw_fault is 0. has_occupancy spans every row of the equipment (not only rows with a
-- known CO2), matching pandas vav1_occupied_mask's whole-column notna().any(). A missing CO2 sample is unknown: never a
-- fault, not covered time. A NULL row stays on the timeline
-- (raw_fault 0, so it breaks the streak and ends the previous sample's hold at its own timestamp, as pandas).
-- An equipment with no known CO2 sample at all returns fault_hours NULL (pandas SKIPPED_MISSING_ROLES).
WITH h AS (
  SELECT
    equipment_id,
    timestamp_utc,
    occupancy_status,
    zone_air_co2,
    CASE WHEN zone_air_co2 IS NOT NULL THEN 1 ELSE 0 END AS co2_known,
    MAX(CASE WHEN occupancy_status IS NOT NULL THEN 1 ELSE 0 END) OVER (PARTITION BY equipment_id) AS has_occupancy,
    CAST(CASE WHEN zone_air_co2 > {{CO2_HIGH_PPM}} THEN 1 ELSE 0 END AS INT) AS band_fault
  FROM history
),
base AS (
  SELECT
    equipment_id,
    timestamp_utc,
    co2_known,
    CAST(CASE
{{> require_occupied_off}}
      ELSE band_fault
    END AS INT) AS raw_fault
  FROM h
),
{{> elapsed_hold}},
{{> confirm_streak}},
final AS (
  SELECT
    equipment_id,
    held_seconds,
    co2_known,
    timestamp_utc,
    CASE WHEN raw_fault = 1 AND streak_elapsed >= {{CONFIRM_SECONDS}} THEN 1 ELSE 0 END AS confirmed
  FROM ranked
)
SELECT
  equipment_id,
  CASE WHEN SUM(co2_known) = 0 THEN NULL
       ELSE SUM(CASE WHEN confirmed = 1 THEN held_seconds ELSE 0.0 END) / 3600.0 END AS fault_hours,
  SUM(CASE WHEN co2_known = 1 THEN held_seconds ELSE 0.0 END) / 3600.0 AS covered_hours,
  100.0 * SUM(CASE WHEN confirmed = 1 THEN held_seconds ELSE 0.0 END)
    / NULLIF(SUM(CASE WHEN co2_known = 1 THEN held_seconds ELSE 0.0 END), 0.0) AS fault_pct
FROM final
GROUP BY equipment_id;

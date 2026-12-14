-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- Inputs must be scoped to one tenant/site and cadence; see README.md.
-- zone_co2_hi.sql: ZONE-CO2-HI, zone CO2 above a common indicator level while occupied (confirm window).
-- ASHRAE 62.1 practice: about 1000 ppm is a widely used indicator of under-ventilation; it is not a 62.1 limit.
-- Occupancy is VAV-1's: with no non-null occupancy_status for the equipment (no modeled occupancy, no calendar) the zone
-- is NOT_ASSESSED_NO_OCCUPANCY: the output skip shape (#2008 Option A), fault_hours NULL and covered_hours 0, never a
-- clean pass. has_occupancy spans every row of the equipment (not only rows with a
-- known CO2), matching pandas vav1_occupied_mask's whole-column notna().any(). A missing CO2 sample is unknown: never a
-- fault, not covered time. A NULL row stays on the timeline
-- (raw_fault 0, so it breaks the streak and ends the previous sample's hold at its own timestamp, as pandas).
-- An equipment with no known CO2 sample at all returns fault_hours NULL (pandas SKIPPED_MISSING_ROLES).
WITH {{> occupancy_hold_asof}},
h AS (
  SELECT
    h.equipment_id,
    h.timestamp_utc,
    oe.has_occupancy,
    oa.occ_known,
    oa.occ_unoccupied,
    h.zone_air_co2,
    CASE WHEN h.zone_air_co2 IS NOT NULL THEN 1 ELSE 0 END AS co2_known,
    CAST(CASE WHEN h.zone_air_co2 > {{CO2_HIGH_PPM}} THEN 1 ELSE 0 END AS INT) AS band_fault
  FROM history h
  LEFT JOIN occ_equip oe ON oe.equipment_id = h.equipment_id
  LEFT JOIN occ_asof oa ON oa.equipment_id = h.equipment_id AND oa.timestamp_utc = h.timestamp_utc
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
{{> skip_required}},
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
  f.equipment_id,
  CASE WHEN MAX(COALESCE(sk.skip_equipment, 0)) = 1 THEN NULL
       WHEN SUM(f.co2_known) = 0 THEN NULL
       ELSE SUM(CASE WHEN f.confirmed = 1 THEN f.held_seconds ELSE 0.0 END) / 3600.0 END AS fault_hours,
  CASE WHEN MAX(COALESCE(sk.skip_equipment, 0)) = 1 THEN 0.0
       ELSE SUM(CASE WHEN f.co2_known = 1 THEN f.held_seconds ELSE 0.0 END) / 3600.0 END AS covered_hours,
  CASE WHEN MAX(COALESCE(sk.skip_equipment, 0)) = 1 THEN NULL
       ELSE 100.0 * SUM(CASE WHEN f.confirmed = 1 THEN f.held_seconds ELSE 0.0 END)
         / NULLIF(SUM(CASE WHEN f.co2_known = 1 THEN f.held_seconds ELSE 0.0 END), 0.0) END AS fault_pct
FROM final f
LEFT JOIN skip sk ON f.equipment_id = sk.equipment_id
GROUP BY f.equipment_id;
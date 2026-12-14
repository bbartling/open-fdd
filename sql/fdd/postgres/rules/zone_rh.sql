-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- Inputs must be scoped to one tenant/site and cadence; see README.md.
-- zone_rh.sql: ZONE-RH, relative humidity outside a band while occupied (confirm window).
-- Band: 30 to 60 %RH is a commonly used range, tunable per site (healthcare spaces follow ASHRAE 170 and differ).
-- A zone is judged by its zone_air_relative_humidity. An air handler (no zone sensor) is judged by its
-- return_air_relative_humidity, and only while its supply fan is proven running (status above FAN_ON_MIN, else command
-- above FAN_ON_MIN, as pandas). A sample with no fan state at all (no zone sensor, no status, no command) is not assessed: it
-- leaves the covered time, and an equipment with no fan point at all gives fault_hours NULL and covered_hours 0. Occupancy is VAV-1's: with no non-null occupancy_status for the equipment
-- the equipment is NOT_ASSESSED_NO_OCCUPANCY: the output skip shape (#2008 Option A), fault_hours NULL and covered_hours 0.
-- has_occupancy spans every row of the equipment (not only rows
-- with a known humidity), matching pandas vav1_occupied_mask's whole-column notna().any(). A missing humidity sample is
-- unknown: never a fault. A NULL-humidity row stays on the
-- timeline (raw_fault 0, so it breaks the streak and ends the previous sample's hold at its own timestamp, as pandas) but is
-- not assessed, so not covered time. An equipment with no known humidity sample at all returns fault_hours NULL
-- (pandas SKIPPED_MISSING_ROLES).
WITH {{> occupancy_hold_asof}},
j AS (
  SELECT
    equipment_id,
    timestamp_utc,
    COALESCE(zone_air_relative_humidity, return_air_relative_humidity) AS rh,
    CASE
      WHEN zone_air_relative_humidity IS NOT NULL THEN 1
      WHEN supply_fan_operating_status IS NOT NULL THEN CASE WHEN supply_fan_operating_status > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
      WHEN supply_fan_command IS NOT NULL THEN CASE WHEN supply_fan_command > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
      ELSE 0
    END AS judged,
    CASE
      WHEN COALESCE(zone_air_relative_humidity, return_air_relative_humidity) IS NOT NULL
       AND (zone_air_relative_humidity IS NOT NULL
         OR supply_fan_operating_status IS NOT NULL
         OR supply_fan_command IS NOT NULL)
      THEN 1 ELSE 0
    END AS assessed
  FROM history
),
h AS (
  SELECT
    j.equipment_id,
    j.timestamp_utc,
    oe.has_occupancy,
    oa.occ_known,
    oa.occ_unoccupied,
    j.assessed,
    CAST(CASE WHEN j.judged = 1 AND (j.rh < {{RH_LO}} OR j.rh > {{RH_HI}}) THEN 1 ELSE 0 END AS INT) AS band_fault
  FROM j
  LEFT JOIN occ_equip oe ON oe.equipment_id = j.equipment_id
  LEFT JOIN occ_asof oa ON oa.equipment_id = j.equipment_id AND oa.timestamp_utc = j.timestamp_utc
),
base AS (
  SELECT
    equipment_id,
    timestamp_utc,
    assessed,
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
    assessed,
    timestamp_utc,
    CASE WHEN raw_fault = 1 AND streak_elapsed >= {{CONFIRM_SECONDS}} THEN 1 ELSE 0 END AS confirmed
  FROM ranked
)
SELECT
  f.equipment_id,
  CASE WHEN MAX(COALESCE(sk.skip_equipment, 0)) = 1 THEN NULL
       WHEN SUM(f.assessed) = 0 THEN NULL
       ELSE SUM(CASE WHEN f.confirmed = 1 THEN f.held_seconds ELSE 0.0 END) / 3600.0 END AS fault_hours,
  CASE WHEN MAX(COALESCE(sk.skip_equipment, 0)) = 1 THEN 0.0
       ELSE SUM(CASE WHEN f.assessed = 1 THEN f.held_seconds ELSE 0.0 END) / 3600.0 END AS covered_hours,
  CASE WHEN MAX(COALESCE(sk.skip_equipment, 0)) = 1 THEN NULL
       ELSE 100.0 * SUM(CASE WHEN f.confirmed = 1 THEN f.held_seconds ELSE 0.0 END)
         / NULLIF(SUM(CASE WHEN f.assessed = 1 THEN f.held_seconds ELSE 0.0 END), 0.0) END AS fault_pct
FROM final f
LEFT JOIN skip sk ON f.equipment_id = sk.equipment_id
GROUP BY f.equipment_id;

-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- Inputs must be scoped to one tenant/site and cadence; see README.md.
-- vav1_comfort_fault.sql — zone comfort band with confirm window (Open-FDD parity)
-- When occupancy_status is present, require_occupied (default 1) scores the band only
-- while occupied. The rule runner synthesizes occupancy_status from the saved Overview
-- calendar (session occupancy_schedule) when no modeled occupancy_status exists.
-- With neither signal (no non-null occupancy_status for the equipment) the zone is
-- NOT_ASSESSED_NO_OCCUPANCY: the output skip shape (#2008 Option A), fault_hours NULL and
-- covered_hours 0, never a clean pass. Unoccupied setback stays on VAV-2.
-- has_occupancy and occupancy gaps use occupancy_hold_asof (ADR-015). Zone temperature gaps
-- use zone_temp_hold_asof; unknown samples are not faulted and not covered time.
-- OFDD-065: do not reference supply_fan_command here. Zone-only parquet schemas
-- often lack supply_fan_command; the rule is then → SKIPPED_MISSING_ROLES.
WITH {{> occupancy_hold_asof}},
{{> zone_temp_hold_asof}},
h AS (
  SELECT
    h.equipment_id,
    h.timestamp_utc,
    oe.has_occupancy,
    oa.occ_known,
    oa.occ_unoccupied,
    za.zt_known,
    za.zone_air_temperature,
    CAST(CASE
      WHEN za.zt_known = 0 OR za.zone_air_temperature IS NULL THEN 0
      WHEN za.zone_air_temperature < {{ZONE_T_LO}} OR za.zone_air_temperature > {{ZONE_T_HI}} THEN 1
      ELSE 0
    END AS INT) AS band_fault
  FROM history h
  LEFT JOIN occ_equip oe ON oe.equipment_id = h.equipment_id
  LEFT JOIN occ_asof oa ON oa.equipment_id = h.equipment_id AND oa.timestamp_utc = h.timestamp_utc
  LEFT JOIN zt_asof za ON za.equipment_id = h.equipment_id AND za.timestamp_utc = h.timestamp_utc
),
base AS (
  SELECT
    equipment_id,
    timestamp_utc,
    zt_known,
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
    zt_known,
    timestamp_utc,
    CASE WHEN raw_fault = 1 AND streak_elapsed >= {{CONFIRM_SECONDS}} THEN 1 ELSE 0 END AS confirmed
  FROM ranked
)
SELECT
  f.equipment_id,
  CASE WHEN MAX(COALESCE(sk.skip_equipment, 0)) = 1 THEN NULL
       WHEN SUM(f.zt_known) = 0 THEN NULL
       ELSE SUM(CASE WHEN f.confirmed = 1 THEN f.held_seconds ELSE 0.0 END) / 3600.0 END AS fault_hours,
  CASE WHEN MAX(COALESCE(sk.skip_equipment, 0)) = 1 THEN 0.0
       ELSE SUM(CASE WHEN f.zt_known = 1 THEN f.held_seconds ELSE 0.0 END) / 3600.0 END AS covered_hours,
  CASE WHEN MAX(COALESCE(sk.skip_equipment, 0)) = 1 THEN NULL
       ELSE 100.0 * SUM(CASE WHEN f.confirmed = 1 THEN f.held_seconds ELSE 0.0 END)
         / NULLIF(SUM(CASE WHEN f.zt_known = 1 THEN f.held_seconds ELSE 0.0 END), 0.0) END AS fault_pct
FROM final f
LEFT JOIN skip sk ON f.equipment_id = sk.equipment_id
GROUP BY f.equipment_id;
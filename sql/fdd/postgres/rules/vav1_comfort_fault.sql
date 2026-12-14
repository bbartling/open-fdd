-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- Inputs must be scoped to one tenant/site and cadence; see README.md.
-- vav1_comfort_fault.sql — zone comfort band with confirm window (Open-FDD parity)
-- When occupancy_status is present, require_occupied (default 1) scores the band only
-- while occupied. The rule runner synthesizes occupancy_status from the saved Overview
-- calendar (session occupancy_schedule) when no modeled occupancy_status exists.
-- With neither signal (no non-null occupancy_status for the equipment) the zone is
-- NOT_ASSESSED_NO_OCCUPANCY: the output skip shape (#2008 Option A), fault_hours NULL and
-- covered_hours 0, never a clean pass. Unoccupied setback stays on VAV-2.
-- Partial occupancy and zone temperature gaps use hold-asof (ADR-015); unknown samples are
-- not faulted and not covered time (output_simple_cov).
-- OFDD-065: do not reference supply_fan_command here. Zone-only parquet schemas
-- often lack supply_fan_command; the rule is then → SKIPPED_MISSING_ROLES.
WITH {{> zone_occ_hold_asof}},
h AS (
  SELECT
    h.equipment_id,
    h.timestamp_utc,
    oe.has_occupancy,
    oa.occ_known,
    oa.occ_unoccupied,
    za.zt_known,
    za.zone_air_temperature,
    CAST(CASE WHEN za.zt_known = 0 OR za.zone_air_temperature IS NULL THEN 0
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
    zt_known AS cov_known,
    CAST(CASE
{{> require_occupied_off_hold}}
      ELSE band_fault
    END AS INT) AS raw_fault
  FROM h
),
{{> elapsed_hold}},
{{> confirm_streak}},
{{> skip_required}},
{{> final_confirmed_cov}}
{{> output_simple_cov}}

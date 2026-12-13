-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- Inputs must be scoped to one tenant/site and cadence; see README.md.
-- vav1_comfort_fault.sql — zone comfort band with confirm window (Open-FDD parity)
-- When occupancy_status is present, require_occupied (default 1) scores the band only
-- while occupied. The rule runner synthesizes occupancy_status from the saved Overview
-- calendar (session occupancy_schedule) when no modeled occupancy_status exists.
-- With neither signal (no non-null occupancy_status for the equipment) the zone is
-- NOT_ASSESSED_NO_OCCUPANCY: the output skip shape (#2008 Option A), fault_hours NULL and
-- covered_hours 0, never a clean pass. Unoccupied setback stays on VAV-2.
-- OFDD-065: do not reference supply_fan_command here. Zone-only parquet schemas
-- often lack supply_fan_command; the rule is then → SKIPPED_MISSING_ROLES.
WITH h AS (
  SELECT
    equipment_id,
    timestamp_utc,
    zone_air_temperature,
    occupancy_status,
    MAX(CASE WHEN occupancy_status IS NOT NULL THEN 1 ELSE 0 END) OVER (PARTITION BY equipment_id) AS has_occupancy,
    CAST(CASE WHEN zone_air_temperature < {{ZONE_T_LO}} OR zone_air_temperature > {{ZONE_T_HI}} THEN 1 ELSE 0 END AS INT) AS band_fault
  FROM history
  WHERE zone_air_temperature IS NOT NULL
),
base AS (
  SELECT
    equipment_id,
    timestamp_utc,
    CAST(CASE
{{> require_occupied_off}}
      ELSE band_fault
    END AS INT) AS raw_fault
  FROM h
),
{{> elapsed_hold}},
{{> confirm_streak}},
{{> skip_required}},
{{> final_confirmed}}
{{> output_simple}}

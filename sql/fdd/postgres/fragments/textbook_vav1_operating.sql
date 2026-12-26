-- Textbook plumbing (textbook_vav1_operating).
-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- Inputs must be scoped to one tenant/site and cadence; see README.md.
-- vav1_comfort_fault.sql — zone comfort band with confirm window (Open-FDD parity)
-- When occupancy_status is present, require_occupied (default 1) scores the band only
-- while occupied. The rule runner synthesizes occupancy_status from the saved Overview
-- calendar (session occupancy_schedule) when no modeled occupancy_status exists.
-- With neither signal (no non-null occupancy_status for the equipment) the zone is
-- NOT_ASSESSED_NO_OCCUPANCY: the output skip shape (#2008 Option A), fault_hours NULL and
-- covered_hours 0, never a clean pass. Unoccupied setback stays on VAV-2.
-- An occupancy or zone temperature without a value on the row is unknown (ADR-015): not faulted and not covered time
-- (output_simple_cov).
-- OFDD-065: do not reference supply_fan_command here. Zone-only parquet schemas
-- often lack supply_fan_command; the rule is then → SKIPPED_MISSING_ROLES.
h AS (
  SELECT
    h.equipment_id,
    h.timestamp_utc,
    CASE WHEN COUNT(h.occupancy_status) OVER (PARTITION BY h.equipment_id) > 0 THEN 1 ELSE 0 END AS has_occupancy,
    CASE WHEN h.occupancy_status IS NOT NULL THEN 1 ELSE 0 END AS occ_known,
    CASE WHEN {{> portable_unoccupied}} THEN 1 ELSE 0 END AS occ_unoccupied,
    CASE WHEN h.zone_air_temperature IS NOT NULL THEN 1 ELSE 0 END AS zt_known,
    h.zone_air_temperature
  FROM history h
)

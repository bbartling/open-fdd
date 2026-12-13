-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- Inputs must be scoped to one tenant/site and cadence; see README.md.
-- cmd1_fan_mismatch.sql — Fan cmd/status mismatch
WITH h AS (
  SELECT
    equipment_id,
    timestamp_utc,
    supply_fan_command AS fan,
    supply_fan_operating_status
  FROM history
),
base AS (
  SELECT
    equipment_id,
    timestamp_utc,
        CAST(CASE
          WHEN fan IS NULL OR supply_fan_operating_status IS NULL THEN 0
          WHEN (fan > {{FAN_ON_MIN}}) <> (supply_fan_operating_status > {{FAN_ON_MIN}}) THEN 1
          ELSE 0
        END AS INT) AS raw_fault
  FROM h
),
{{> elapsed_hold}},
{{> confirm_streak}},
{{> skip_required}},
{{> final_confirmed}}
{{> output_simple}}

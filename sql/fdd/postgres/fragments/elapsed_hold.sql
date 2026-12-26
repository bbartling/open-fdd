-- Shared forward sample-and-hold CTE ({{> elapsed_hold}}).
-- Requires a prior CTE named base with equipment_id, timestamp_utc and raw_fault; uses {{MAX_GAP_HOURS}} and {{REQUIRED_ROLES_KNOWN}}
-- (filled from the registry's required_roles). Adds held_seconds and gap_after.
-- Unknown is neither a pass nor a fault (ADR-015): a sample earns no time, and ends the streak, when the rule could not judge it
-- (raw_fault NULL) or an input it requires has no value.
inputs_known AS (
  SELECT h.equipment_id, h.timestamp_utc, CASE WHEN {{REQUIRED_ROLES_KNOWN}} THEN 1 ELSE 0 END AS known
  FROM history h
),
elapsed_hold AS (
  -- Forward sample-and-hold. A gap longer than MAX_GAP_HOURS is unknown:
  -- it is not fault time, not covered time, and it breaks confirmation.
  -- The last sample has no forward interval.
  SELECT
    stepped.*,
    CASE
      WHEN stepped.raw_fault IS NULL OR stepped.inputs_known = 0
        OR stepped.dt_seconds IS NULL
        OR stepped.dt_seconds <= 0.0
        OR stepped.dt_seconds > ({{MAX_GAP_HOURS}} * 3600.0)
      THEN 0.0
      ELSE stepped.dt_seconds
    END AS held_seconds,
    CASE
      WHEN stepped.dt_seconds > ({{MAX_GAP_HOURS}} * 3600.0) OR stepped.inputs_known = 0 THEN 1
      ELSE 0
    END AS gap_after
  FROM (
    SELECT
      src.*,
      ik.known AS inputs_known,
      EXTRACT(EPOCH FROM (
        LEAD(src.timestamp_utc) OVER (
          PARTITION BY src.equipment_id ORDER BY src.timestamp_utc
        ) - src.timestamp_utc
      )) AS dt_seconds
    FROM base src
    LEFT JOIN inputs_known ik ON ik.equipment_id = src.equipment_id AND ik.timestamp_utc = src.timestamp_utc
  ) stepped
)

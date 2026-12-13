-- Equipment-level skip when any required role is NULL on every row (#2008 Option A).
-- {{REQUIRED_ROLES_ALL_NULL}} is filled from registry required_roles (COUNT(role) = 0).
-- outdoor_air_intake_temperature uses the effective value: the BAS role when any sample is
-- bound, otherwise the weather series (history column or weather-table as-of). Alias h is
-- the history source so that predicate can correlate. Per-sample NULLs are unchanged.
skip AS (
  SELECT h.equipment_id,
    CASE WHEN {{REQUIRED_ROLES_ALL_NULL}} THEN 1 ELSE 0 END AS skip_equipment
  FROM history h
  GROUP BY h.equipment_id
)

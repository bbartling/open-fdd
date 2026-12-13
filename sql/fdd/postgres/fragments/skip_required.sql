-- Equipment-level skip when any required role is NULL on every row (#2008 Option A).
-- {{REQUIRED_ROLES_ALL_NULL}} is filled from registry required_roles (COUNT(role) = 0),
-- plus occupancy_status when the rule has require_occupied. Per-sample NULLs are unchanged.
skip AS (
  SELECT equipment_id,
    CASE WHEN {{REQUIRED_ROLES_ALL_NULL}} THEN 1 ELSE 0 END AS skip_equipment
  FROM history
  GROUP BY equipment_id
)

-- Shared fan-on CASE: status then command; missing fan assumed off (ELSE 0).
-- FCU screening rules use this. Prefer fan_on_else_null when unknown must stay NULL (#1916).
CASE
  WHEN supply_fan_operating_status IS NOT NULL THEN CASE WHEN supply_fan_operating_status > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
  WHEN supply_fan_command IS NOT NULL THEN CASE WHEN supply_fan_command > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
  ELSE 0
END

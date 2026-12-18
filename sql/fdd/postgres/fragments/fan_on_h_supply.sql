-- Supply-fan operating context: status else command above FAN_ON_MIN ({{> fan_on_h_supply}}).
h AS (
  SELECT
    *,
    CASE
      WHEN supply_fan_operating_status IS NOT NULL THEN CASE WHEN CAST(supply_fan_operating_status AS DOUBLE PRECISION) > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
      WHEN supply_fan_command IS NOT NULL THEN CASE WHEN CAST(supply_fan_command AS DOUBLE PRECISION) > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
      ELSE NULL
    END AS fan_on
  FROM history
)

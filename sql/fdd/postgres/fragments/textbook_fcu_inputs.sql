-- Standard FCU screening inputs ({{> textbook_fcu_inputs}}).
normalized AS (
  SELECT equipment_id, timestamp_utc, discharge_air_temperature, zone_air_temperature, zone_air_co2,
    heating_valve_position_command AS htg,
    cooling_valve_position_command AS clg,
    damper_position_command AS dcmd,
    damper_position AS dpos,
    {{> fan_on_else_0}} AS fan_on
  FROM history
)

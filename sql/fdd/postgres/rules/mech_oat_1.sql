-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- mech_oat_1.sql — Mechanical cooling below 15.6 °C web OAT
-- Web dry bulb via equipment sample or wx as-of; never BAS outdoor_air_intake_temperature.
WITH {{> wx_oa_asof}},
h AS (
  SELECT
    h.equipment_id,
    h.timestamp_utc,
    {{> mech_oat_weather_asof}}
    {{> mech_proof_role_columns}}
  FROM history h
  LEFT JOIN wx_oa_asof wx_oa ON wx_oa.timestamp_utc = h.timestamp_utc
),
{{> mech_proof_pick}},
base AS (
  SELECT
    h.equipment_id,
    h.timestamp_utc,
    CAST(CASE
      WHEN h.weather_service_air_temperature IS NULL THEN 0
      WHEN h.weather_service_air_temperature >= {{MECH_OAT_MAX}} THEN 0
      {{> mech_proof_fault_when}}
      ELSE 0
    END AS INT) AS raw_fault
  FROM h
  JOIN proof_pick pp ON pp.equipment_id = h.equipment_id
),
{{> elapsed_hold}},
{{> confirm_streak}},
{{> final_confirmed}}
SELECT
  equipment_id,
  SUM(CASE WHEN confirmed = 1 THEN held_seconds ELSE 0.0 END) / 3600.0 AS fault_hours,
  SUM(held_seconds) / 3600.0 AS covered_hours,
  100.0 * SUM(CASE WHEN confirmed = 1 THEN held_seconds ELSE 0.0 END) / NULLIF(SUM(held_seconds), 0.0) AS fault_pct
FROM final
GROUP BY equipment_id;

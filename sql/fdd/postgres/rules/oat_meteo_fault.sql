-- OAT-METEO: BAS OAT vs web reference exceeds OAT_ERR
WITH {{> oat_meteo_bindings}},
{{> wx_oa_asof}},
{{> oat_meteo_point_timeline}},
base AS (
  SELECT
    point_id AS equipment_id,
    timestamp_utc,
    cov_known,
    CAST(CASE
      WHEN cov_known = 0 THEN 0
      WHEN ABS(outdoor_air_intake_temperature - ref_oa_t) > {{OAT_ERR}} THEN 1
      ELSE 0
    END AS INT) AS raw_fault
  FROM joined
),
{{> elapsed_hold}},
{{> confirm_streak}},
{{> oat_meteo_equipment_output}}

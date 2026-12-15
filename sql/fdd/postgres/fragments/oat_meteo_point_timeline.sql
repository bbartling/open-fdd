-- OAT-METEO: one BAS OAT series per bound point_id; web reference per sample (#1936/#1949).
point_oat AS (
  SELECT ep.point_id, h.timestamp_utc,
    MAX(h.outdoor_air_intake_temperature) AS outdoor_air_intake_temperature,
    CAST(COUNT(DISTINCT h.equipment_id) AS INT) AS n_reporting
  FROM history h
  JOIN equip_point ep ON ep.equipment_id = h.equipment_id
  GROUP BY ep.point_id, h.timestamp_utc
),
-- Shared points: keep NULL when multiple binders reported the same timestamp (aligned grids).
-- Drop timestamps only one peer reported with NULL OAT (offset-grid phantom samples).
-- Unshared points keep every NULL on the unit timeline.
point_timeline AS (
  SELECT po.point_id, po.timestamp_utc, po.outdoor_air_intake_temperature
  FROM point_oat po
  LEFT JOIN share sh ON sh.point_id = po.point_id
  WHERE COALESCE(sh.n_equip, 1) <= 1
     OR po.outdoor_air_intake_temperature IS NOT NULL
     OR po.n_reporting > 1
),
point_own_web AS (
  SELECT ep.point_id, h.timestamp_utc, MAX(h.weather_service_air_temperature) AS own_web
  FROM history h
  JOIN equip_point ep ON ep.equipment_id = h.equipment_id
  WHERE h.weather_service_air_temperature IS NOT NULL
  GROUP BY ep.point_id, h.timestamp_utc
),
joined AS (
  SELECT
    po.point_id,
    po.timestamp_utc,
    po.outdoor_air_intake_temperature,
    CAST(COALESCE(
      CASE WHEN COALESCE(sh.n_equip, 1) <= 1 THEN pown.own_web END,
      CASE WHEN EXTRACT(EPOCH FROM (po.timestamp_utc - wi.ref_ts)) <= {{WEB_ASOF_BOUND_SECONDS}} THEN wi.ref_val END
    ) AS double precision) AS ref_oa_t,
    CASE
      WHEN po.outdoor_air_intake_temperature IS NULL THEN false
      WHEN COALESCE(
        CASE WHEN COALESCE(sh.n_equip, 1) <= 1 THEN pown.own_web END,
        CASE WHEN EXTRACT(EPOCH FROM (po.timestamp_utc - wi.ref_ts)) <= {{WEB_ASOF_BOUND_SECONDS}} THEN wi.ref_val END
      ) IS NULL THEN false
      ELSE true
    END AS assessable
  FROM point_timeline po
  LEFT JOIN share sh ON sh.point_id = po.point_id
  LEFT JOIN point_own_web pown ON pown.point_id = po.point_id AND pown.timestamp_utc = po.timestamp_utc
  LEFT JOIN wx_oa_asof wi ON wi.timestamp_utc = po.timestamp_utc
),
base AS (
  SELECT
    point_id,
    timestamp_utc,
    assessable,
    CAST(CASE
      WHEN NOT assessable THEN NULL
      WHEN ABS(outdoor_air_intake_temperature - ref_oa_t) > {{OAT_ERR}} THEN 1
      ELSE 0 END AS INT) AS raw_fault
  FROM joined
)

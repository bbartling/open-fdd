-- OAT-METEO: long-format readings and assessable point timeline (#1936/#1949).
point_readings AS (
  SELECT ep.point_id, h.equipment_id, h.timestamp_utc,
    h.outdoor_air_intake_temperature
  FROM history h
  JOIN equip_point ep ON ep.equipment_id = h.equipment_id
),
active_binder AS (
  SELECT point_id, equipment_id
  FROM point_readings
  GROUP BY point_id, equipment_id
  HAVING MAX(outdoor_air_intake_temperature) IS NOT NULL
),
scoped_readings AS (
  SELECT pr.point_id, pr.equipment_id, pr.timestamp_utc, pr.outdoor_air_intake_temperature
  FROM point_readings pr
  LEFT JOIN share sh ON sh.point_id = pr.point_id
  WHERE COALESCE(sh.n_equip, 1) <= 1
     OR EXISTS (
       SELECT 1 FROM active_binder ab
       WHERE ab.point_id = pr.point_id AND ab.equipment_id = pr.equipment_id
     )
),
point_timeline AS (
  SELECT point_id, timestamp_utc,
    MAX(outdoor_air_intake_temperature) AS outdoor_air_intake_temperature
  FROM scoped_readings
  GROUP BY point_id, timestamp_utc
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
    CAST(CASE
      WHEN po.outdoor_air_intake_temperature IS NULL THEN 0
      WHEN COALESCE(
        CASE WHEN COALESCE(sh.n_equip, 1) <= 1 THEN pown.own_web END,
        CASE WHEN EXTRACT(EPOCH FROM (po.timestamp_utc - wi.ref_ts)) <= {{WEB_ASOF_BOUND_SECONDS}} THEN wi.ref_val END
      ) IS NULL THEN 0
      ELSE 1
    END AS INT) AS cov_known
  FROM point_timeline po
  LEFT JOIN share sh ON sh.point_id = po.point_id
  LEFT JOIN point_own_web pown ON pown.point_id = po.point_id AND pown.timestamp_utc = po.timestamp_utc
  LEFT JOIN wx_oa_asof wi ON wi.timestamp_utc = po.timestamp_utc
)

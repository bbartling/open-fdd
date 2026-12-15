-- OAT-METEO: long-format point readings and timeline; web reference per sample (#1936/#1949).
point_readings AS (
  SELECT ep.point_id, h.equipment_id, h.timestamp_utc,
    h.outdoor_air_intake_temperature
  FROM history h
  JOIN equip_point ep ON ep.equipment_id = h.equipment_id
),
read_counts AS (
  SELECT point_id, equipment_id, COUNT(*) AS n_rows
  FROM point_readings
  WHERE equipment_id IS NOT NULL
  GROUP BY point_id, equipment_id
),
max_rows AS (
  SELECT point_id, MAX(n_rows) AS n_rows
  FROM read_counts
  GROUP BY point_id
),
ref_equip AS (
  SELECT rc.point_id, MIN(rc.equipment_id) AS equipment_id
  FROM read_counts rc
  JOIN max_rows mx ON mx.point_id = rc.point_id AND mx.n_rows = rc.n_rows
  GROUP BY rc.point_id
),
reference_ts AS (
  SELECT DISTINCT pr.point_id, pr.timestamp_utc
  FROM point_readings pr
  JOIN ref_equip re ON re.point_id = pr.point_id AND re.equipment_id = pr.equipment_id
),
point_oat AS (
  SELECT point_id, timestamp_utc,
    MAX(outdoor_air_intake_temperature) AS outdoor_air_intake_temperature,
    CAST(COUNT(DISTINCT equipment_id) AS INT) AS n_reporting
  FROM point_readings
  GROUP BY point_id, timestamp_utc
),
-- Shared points: keep non-NULL, aligned multi-binder NULL (n_reporting>1), and NULL on the
-- reference binder cadence (real sensor sample). Drop peer-only offset timestamps with NULL only.
point_timeline AS (
  SELECT po.point_id, po.timestamp_utc, po.outdoor_air_intake_temperature
  FROM point_oat po
  LEFT JOIN share sh ON sh.point_id = po.point_id
  WHERE COALESCE(sh.n_equip, 1) <= 1
     OR po.outdoor_air_intake_temperature IS NOT NULL
     OR po.n_reporting > 1
     OR (
       po.outdoor_air_intake_temperature IS NULL
       AND EXISTS (
         SELECT 1 FROM reference_ts rt
         WHERE rt.point_id = po.point_id AND rt.timestamp_utc = po.timestamp_utc
       )
     )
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
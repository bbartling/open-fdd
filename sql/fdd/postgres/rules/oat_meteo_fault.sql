-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- Inputs must be scoped to one tenant/site and cadence; see README.md.
-- oat_meteo_fault.sql — BAS OAT vs meteo reference (|Δ| > threshold) + confirm
-- Storage is SI (metric-c-v2): outdoor_air_intake_temperature and the web reference are °C; OAT_ERR is a temperature difference in K.
-- Web OAT per sample (#1936): the equipment's own weather_service_air_temperature, else the site weather joined as-of (carry the
-- last web sample forward up to WEB_ASOF_BOUND_SECONDS = web cadence + margin from registry). The equipment column is never shared
-- across equipment. Beyond the bound with no own value the sample is not compared (not-assessed seconds, never a no-fault).
-- Physical OAT (#1949): several units may bind the same outdoor_air_intake_temperature point. The |Δ| compare and confirm streak
-- run once per bound point_id (input_point), not once per equipment_id; every user receives the same fault_hours with shared_point set
-- when more than one equipment_id maps to that point_id. Site rollups dedupe on (rule_id, subject_point_id).
-- Targeting is registry equipment_kinds (ahu) plus the package stamp applied
-- after this query. This file does not filter equipment_id by prefix or LIKE.
WITH oat_role AS (
  SELECT equipment_id, point_id
  FROM input_point
  WHERE role = 'outdoor_air_intake_temperature'
),
equip_point AS (
  SELECT DISTINCT h.equipment_id, COALESCE(b.point_id, h.equipment_id) AS point_id
  FROM history h
  LEFT JOIN oat_role b USING (equipment_id)
),
-- Plugin loads history one equipment at a time; sharing comes from site-wide input_point, not history rows.
share AS (
  SELECT point_id, CAST(COUNT(DISTINCT equipment_id) AS INT) AS n_equip
  FROM oat_role
  GROUP BY point_id
),
web_dedup AS (
  SELECT timestamp_utc, MAX(weather_service_air_temperature) AS ref_val
  FROM weather
  WHERE weather_service_air_temperature IS NOT NULL
  GROUP BY timestamp_utc
),
web_pos AS (
  SELECT timestamp_utc, asof_kind, MAX(CASE WHEN asof_kind = 0 THEN timestamp_utc END) OVER (ORDER BY timestamp_utc, asof_kind ROWS UNBOUNDED PRECEDING) AS ref_ts
  FROM (
    SELECT timestamp_utc, 0 AS asof_kind FROM web_dedup
    UNION ALL
    SELECT DISTINCT timestamp_utc, 1 AS asof_kind FROM history
  ) web_times
),
web_intervals AS (
  SELECT p.timestamp_utc, w.timestamp_utc AS ref_ts, w.ref_val
  FROM web_pos p
  JOIN web_dedup w ON w.timestamp_utc = p.ref_ts
  WHERE p.asof_kind = 1
),
point_oat AS (
  SELECT ep.point_id, h.timestamp_utc,
    MAX(h.outdoor_air_intake_temperature) AS outdoor_air_intake_temperature
  FROM history h
  JOIN equip_point ep ON ep.equipment_id = h.equipment_id
  WHERE h.outdoor_air_intake_temperature IS NOT NULL
  GROUP BY ep.point_id, h.timestamp_utc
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
  FROM point_oat po
  LEFT JOIN share sh ON sh.point_id = po.point_id
  LEFT JOIN point_own_web pown ON pown.point_id = po.point_id AND pown.timestamp_utc = po.timestamp_utc
  LEFT JOIN web_intervals wi ON wi.timestamp_utc = po.timestamp_utc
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
),
elapsed_hold AS (
  SELECT
    stepped.*,
    CASE
      WHEN NOT assessable THEN 0.0
      WHEN stepped.dt_seconds IS NULL
        OR stepped.dt_seconds <= 0.0
        OR stepped.dt_seconds > ({{MAX_GAP_HOURS}} * 3600.0)
      THEN 0.0
      ELSE stepped.dt_seconds
    END AS held_seconds,
    CASE
      WHEN stepped.dt_seconds > ({{MAX_GAP_HOURS}} * 3600.0) THEN 1
      ELSE 0
    END AS gap_after
  FROM (
    SELECT
      src.*,
      EXTRACT(EPOCH FROM (
        LEAD(src.timestamp_utc) OVER (
          PARTITION BY src.point_id ORDER BY src.timestamp_utc
        ) - src.timestamp_utc
      )) AS dt_seconds
    FROM base src
  ) stepped
),
lagged AS (
  SELECT
    *,
    CASE
      WHEN NOT assessable THEN 1
      WHEN raw_fault = LAG(raw_fault) OVER (PARTITION BY point_id ORDER BY timestamp_utc)
       AND COALESCE(LAG(gap_after) OVER (PARTITION BY point_id ORDER BY timestamp_utc), 0) = 0
       AND COALESCE(LAG(assessable) OVER (PARTITION BY point_id ORDER BY timestamp_utc), false)
      THEN 0 ELSE 1
    END AS is_new_streak
  FROM elapsed_hold
),
grp AS (
  SELECT
    *,
    SUM(is_new_streak)
      OVER (PARTITION BY point_id ORDER BY timestamp_utc ROWS UNBOUNDED PRECEDING) AS streak_id
  FROM lagged
),
ranked AS (
  SELECT
    *,
    SUM(held_seconds) OVER (
      PARTITION BY point_id, streak_id ORDER BY timestamp_utc
      ROWS UNBOUNDED PRECEDING
    ) AS streak_elapsed
  FROM grp
),
scored AS (
  SELECT
    point_id,
    timestamp_utc,
    held_seconds,
    CASE
      WHEN assessable AND raw_fault = 1 AND streak_elapsed >= {{CONFIRM_SECONDS}} THEN 1
      ELSE 0
    END AS confirmed
  FROM ranked
),
point_scores AS (
  SELECT
    point_id,
    SUM(CASE WHEN confirmed = 1 THEN held_seconds ELSE 0.0 END) / 3600.0 AS fault_hours,
    SUM(held_seconds) / 3600.0 AS covered_hours,
    100.0 * SUM(CASE WHEN confirmed = 1 THEN held_seconds ELSE 0.0 END)
      / NULLIF(SUM(held_seconds), 0.0) AS fault_pct
  FROM scored
  GROUP BY point_id
),
-- Per-equipment timeline rows; the summary SELECT below reads point_scores instead.
final AS (
  SELECT ep.equipment_id, s.timestamp_utc, s.held_seconds, s.confirmed
  FROM scored s
  JOIN equip_point ep ON ep.point_id = s.point_id
)
SELECT
  ep.equipment_id,
  ep.point_id AS subject_point_id,
  CASE WHEN COALESCE(sh.n_equip, 1) > 1 THEN 1 ELSE 0 END AS shared_point,
  ps.fault_hours,
  ps.covered_hours,
  ps.fault_pct
FROM equip_point ep
LEFT JOIN share sh ON sh.point_id = ep.point_id
LEFT JOIN point_scores ps ON ps.point_id = ep.point_id;

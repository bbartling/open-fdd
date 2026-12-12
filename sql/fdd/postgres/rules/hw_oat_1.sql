-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- Inputs must be scoped to one tenant/site and cadence; see README.md.
-- hw_oat_1.sql — Hot-water plant proven on above 18.3 °C web OAT (#1782): the summer-lockout twin of MECH-OAT-1.
-- Proven on, per sample: the hot-water pump status (pump_operating_status > 0.05) or the hot-water supply temperature above the
-- running cut (supply_hot_water_temperature > HW_ON_MIN). Neither bound on any sample -> assessment 'no_proof'.
-- Web dry bulb as MECH-OAT-1: the equipment's weather_service_air_temperature, else the weather sidecar joined as-of (latest sample at or before
-- the row, at most WEB_ASOF_BOUND_SECONDS old). No outdoor-air sample at all -> assessment 'no_outdoor_air'.
-- Not assessed: fault_hours NULL, covered_hours 0 and no timeline samples (never a silent pass). A sample with no OAT or
-- with neither proof value is unknown: no covered time (fault_pct denominator) and no timeline sample.
-- Fault: proven on while the web dry bulb AT THAT SAMPLE is above HW_OAT_MIN (never a daily maximum, so a cold morning
-- is never a fault), held for CONFIRM_SECONDS (the settle time).
WITH wx_web_oa_t AS (
  SELECT timestamp_utc AS ref_ts, ref_val
  FROM (
    SELECT timestamp_utc, MAX(weather_service_air_temperature) AS ref_val
    FROM weather
    WHERE weather_service_air_temperature IS NOT NULL
    GROUP BY timestamp_utc
  ) wx_web_oa_t_points
),
wx_web_oa_t_pos AS (
  -- Window as-of (#1927): weather times (asof_kind 0) sort before history times (asof_kind 1) at the same instant, so the running MAX is the
  -- latest weather time at or before each history time (the old range join, without the nested loop).
  SELECT timestamp_utc, asof_kind, MAX(CASE WHEN asof_kind = 0 THEN timestamp_utc END) OVER (ORDER BY timestamp_utc, asof_kind ROWS UNBOUNDED PRECEDING) AS ref_ts
  FROM (
    SELECT ref_ts AS timestamp_utc, 0 AS asof_kind FROM wx_web_oa_t
    UNION ALL
    SELECT DISTINCT timestamp_utc, 1 AS asof_kind FROM history
  ) wx_web_oa_t_times
),
wx_web_oa_t_asof AS (
  SELECT p.timestamp_utc, w.ref_ts, w.ref_val
  FROM wx_web_oa_t_pos p
  JOIN wx_web_oa_t w ON w.ref_ts = p.ref_ts
  WHERE p.asof_kind = 1
),
h AS (
  SELECT
    h.equipment_id,
    h.timestamp_utc,
    COALESCE(h.weather_service_air_temperature,
      CASE WHEN EXTRACT(EPOCH FROM (h.timestamp_utc - wx_web_oa_t.ref_ts)) <= {{WEB_ASOF_BOUND_SECONDS}} THEN wx_web_oa_t.ref_val END) AS weather_service_air_temperature,
    CASE WHEN h.pump_operating_status IS NULL THEN NULL WHEN h.pump_operating_status > 0.05 THEN 1 ELSE 0 END AS c1,
    CASE WHEN h.supply_hot_water_temperature IS NULL THEN NULL WHEN h.supply_hot_water_temperature > {{HW_ON_MIN}} THEN 1 ELSE 0 END AS c2
  FROM history h
  LEFT JOIN wx_web_oa_t_asof wx_web_oa_t
    ON wx_web_oa_t.timestamp_utc = h.timestamp_utc
),
inputs AS (
  SELECT equipment_id,
    CASE
      WHEN COUNT(weather_service_air_temperature) = 0 THEN 'no_outdoor_air'
      WHEN COUNT(c1) + COUNT(c2) = 0 THEN 'no_proof'
      ELSE 'assessed'
    END AS assessment
  FROM h
  GROUP BY equipment_id
),
base AS (
  SELECT
    h.equipment_id,
    h.timestamp_utc,
    i.assessment,
    CASE WHEN h.weather_service_air_temperature IS NOT NULL AND (h.c1 IS NOT NULL OR h.c2 IS NOT NULL) THEN 1 ELSE 0 END AS known,
    CAST(CASE
      WHEN h.weather_service_air_temperature IS NULL THEN 0
      WHEN h.weather_service_air_temperature <= {{HW_OAT_MIN}} THEN 0
      WHEN h.c1 = 1 OR h.c2 = 1 THEN 1
      ELSE 0
    END AS INT) AS raw_fault
  FROM h
  JOIN inputs i ON i.equipment_id = h.equipment_id
),
elapsed_hold AS (
  -- Forward sample-and-hold. A gap longer than MAX_GAP_HOURS is unknown:
  -- it is not fault time, not covered time, and it breaks confirmation.
  -- The last sample has no forward interval.
  SELECT
    stepped.*,
    CASE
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
          PARTITION BY src.equipment_id ORDER BY src.timestamp_utc
        ) - src.timestamp_utc
      )) AS dt_seconds
    FROM base src
  ) stepped
),
lagged AS (
  SELECT
    *,
    CASE
      WHEN raw_fault = LAG(raw_fault) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc)
       AND COALESCE(LAG(gap_after) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc), 0) = 0
      THEN 0 ELSE 1
    END AS is_new_streak
  FROM elapsed_hold
),
grp AS (
  SELECT
    *,
    SUM(is_new_streak)
      OVER (PARTITION BY equipment_id ORDER BY timestamp_utc ROWS UNBOUNDED PRECEDING) AS streak_id
  FROM lagged
),
ranked AS (
  SELECT
    *,
    SUM(held_seconds) OVER (
      PARTITION BY equipment_id, streak_id ORDER BY timestamp_utc
      ROWS UNBOUNDED PRECEDING
    ) AS streak_elapsed
  FROM grp
),
final AS (
  SELECT
    equipment_id,
    CASE WHEN assessment = 'assessed' AND known = 1 THEN held_seconds ELSE 0.0 END AS held_seconds,
    assessment,
    CASE WHEN raw_fault = 1 AND streak_elapsed >= {{CONFIRM_SECONDS}} THEN 1 ELSE 0 END AS confirmed
  FROM ranked
)
SELECT
  equipment_id,
  CASE WHEN MAX(assessment) = 'assessed'
       THEN SUM(CASE WHEN confirmed = 1 THEN held_seconds ELSE 0.0 END) / 3600.0 ELSE NULL END AS fault_hours,
  CASE WHEN MAX(assessment) = 'assessed' THEN SUM(held_seconds) / 3600.0 ELSE 0.0 END AS covered_hours,
  CASE WHEN MAX(assessment) = 'assessed'
       THEN 100.0 * SUM(CASE WHEN confirmed = 1 THEN held_seconds ELSE 0.0 END) / NULLIF(SUM(held_seconds), 0.0)
       ELSE NULL END AS fault_pct,
  MAX(assessment) AS assessment
FROM final
GROUP BY equipment_id;

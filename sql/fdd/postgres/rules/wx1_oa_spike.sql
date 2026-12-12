-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- Inputs must be scoped to one tenant/site and cadence; see README.md.
-- wx1_oa_spike.sql — OA temperature spike
-- Storage is SI (metric-c-v2): outdoor_air_intake_temperature is °C and SPIKE_LIMIT is a temperature difference in K.
-- Gap scaling (matches the pandas twin): the limit grows with the time since the previous row,
-- limit = SPIKE_LIMIT * max(dt / POLL_SECONDS, 1). A gap shorter than the poll leaves the limit unscaled;
-- the first row has no previous row and is never a spike.
WITH h AS (
  SELECT
    equipment_id,
    timestamp_utc,
    outdoor_air_intake_temperature,
    LAG(outdoor_air_intake_temperature) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc) AS prev_oa_t,
    EXTRACT(EPOCH FROM (
      timestamp_utc - LAG(timestamp_utc) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc)
    )) AS back_dt_seconds
  FROM history
),
base AS (
  SELECT
    equipment_id,
    timestamp_utc,
    CAST(CASE
      WHEN outdoor_air_intake_temperature IS NULL OR prev_oa_t IS NULL THEN 0
      WHEN ABS(outdoor_air_intake_temperature - prev_oa_t) > (
        {{SPIKE_LIMIT}} * CASE
          WHEN back_dt_seconds IS NULL OR back_dt_seconds <= {{POLL_SECONDS}} THEN 1.0
          ELSE back_dt_seconds / {{POLL_SECONDS}}
        END
      ) THEN 1
      ELSE 0
    END AS INT) AS raw_fault
  FROM h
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
    held_seconds,
    CASE WHEN raw_fault = 1 AND streak_elapsed >= {{CONFIRM_SECONDS}} THEN 1 ELSE 0 END AS confirmed
  FROM ranked
)
SELECT
  equipment_id,
  SUM(CASE WHEN confirmed = 1 THEN held_seconds ELSE 0.0 END) / 3600.0 AS fault_hours,
  SUM(held_seconds) / 3600.0 AS covered_hours,
  100.0 * SUM(CASE WHEN confirmed = 1 THEN held_seconds ELSE 0.0 END) / NULLIF(SUM(held_seconds), 0.0) AS fault_pct
FROM final
GROUP BY equipment_id;

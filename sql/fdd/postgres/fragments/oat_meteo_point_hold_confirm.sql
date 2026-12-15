-- OAT-METEO: forward hold and confirm on the point timeline (assessable breaks coverage and streaks).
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
)

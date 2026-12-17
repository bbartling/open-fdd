-- SCHED-247 qualifying ON streak confirmation ({{> sched247_confirm_final}}). Requires held and verdict CTEs.
base AS (
  SELECT
    h.equipment_id,
    h.timestamp_utc,
    h.held_seconds,
    h.gap_after,
    CAST(CASE
      WHEN v.assessment = 'assessed'
       AND 100.0 * v.on_seconds / (v.on_seconds + v.off_seconds) >= {{ALWAYS_ON_PCT}}
       AND h.on_bit = 1 THEN 1
      ELSE 0
    END AS INT) AS raw_fault
  FROM held h
  JOIN verdict v ON v.equipment_id = h.equipment_id
),
lagged AS (
  SELECT
    *,
    CASE
      WHEN raw_fault = LAG(raw_fault) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc)
       AND COALESCE(LAG(gap_after) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc), 0) = 0
      THEN 0 ELSE 1
    END AS is_new_streak
  FROM base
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
    timestamp_utc,
    held_seconds,
    CASE WHEN raw_fault = 1 AND streak_elapsed >= {{CONFIRM_SECONDS}} THEN 1 ELSE 0 END AS confirmed
  FROM ranked
)

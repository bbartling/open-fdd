-- VAV-4 two-stage sustain then confirm on cond_fault (requires prior elapsed_hold).
lagged1 AS (
  SELECT
    *,
    CASE
      WHEN cond_fault = LAG(cond_fault) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc)
       AND COALESCE(LAG(gap_after) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc), 0) = 0
      THEN 0 ELSE 1
    END AS is_new1
  FROM elapsed_hold
),
grp1 AS (
  SELECT
    *,
    SUM(is_new1) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc ROWS UNBOUNDED PRECEDING) AS streak1
  FROM lagged1
),
sustained AS (
  SELECT
    *,
    CAST(CASE
      WHEN cond_fault = 1
       AND SUM(held_seconds) OVER (
         PARTITION BY equipment_id, streak1 ORDER BY timestamp_utc
         ROWS UNBOUNDED PRECEDING
       ) >= ({{SUSTAIN_HOURS}} * 3600.0)
      THEN 1 ELSE 0
    END AS INT) AS sustained_fault
  FROM grp1
),
lagged2 AS (
  SELECT
    *,
    CASE
      WHEN sustained_fault = LAG(sustained_fault) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc)
       AND COALESCE(LAG(gap_after) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc), 0) = 0
      THEN 0 ELSE 1
    END AS is_new2
  FROM sustained
),
grp2 AS (
  SELECT
    *,
    SUM(is_new2) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc ROWS UNBOUNDED PRECEDING) AS streak2
  FROM lagged2
),
final AS (
  SELECT
    equipment_id,
    held_seconds,
    proof_active,
    CAST(CASE
      WHEN sustained_fault = 1
       AND SUM(held_seconds) OVER (
         PARTITION BY equipment_id, streak2 ORDER BY timestamp_utc
         ROWS UNBOUNDED PRECEDING
       ) >= {{CONFIRM_SECONDS}}
      THEN 1 ELSE 0
    END AS INT) AS confirmed
  FROM grp2
)

-- One clock per equipment: the aligned SELECT over scratch `history` (sql/fdd/input_contract.json history_grain.alignment).
-- Run once after duplicate rows are collapsed and before any rule. Source timestamps are kept; nothing is bucketed.
-- The equipment's clock is the set of rows its own points share. A row that holds only samples of another clock (run proof of the
-- feeding equipment, weather, a point on a second device) is dropped. On every row that stays, each role has its own sample or, where
-- it has none, its latest earlier one no older than its cap; never a later one. Older than the cap is NULL: unknown (ADR-015).
-- This is the only place a value is carried: a rule reads NULL as unknown and holds nothing itself.
-- The lists in {{...}} hold one entry per contract role, numbered in name order: score_ how well it can be the anchor, off_ on another
-- clock, seen_ the latest [epoch, value] up to the row.
-- MATERIALIZED keeps the planner from copying each list into the next: PostgreSQL then plans it about five times faster.
WITH own_rows AS MATERIALIZED (
  SELECT h.*, {{ALIGN_OWN_COUNT}} AS n_own FROM {{ALIGN_SOURCE}} h
),
-- The anchor is the own role sampled most often together with the equipment's other own roles, then the one sampled most often. The last
-- three digits of a score name the role.
scores AS MATERIALIZED (
  SELECT equipment_id,
    {{ALIGN_SCORES}}
  FROM own_rows GROUP BY equipment_id HAVING SUM(n_own) > 0
),
anchors AS MATERIALIZED (
  SELECT equipment_id, 999 - MOD(GREATEST({{ALIGN_SCORE_NAMES}}), 1000) AS anchor_no FROM scores
),
anchor_rows AS MATERIALIZED (
  SELECT o.*, CASE a.anchor_no {{ALIGN_ON_ANCHOR}} ELSE 0 END AS on_row
  FROM own_rows o JOIN anchors a ON a.equipment_id = o.equipment_id
),
-- On the clock: most of the role's samples land on the anchor's rows.
clocks AS MATERIALIZED (
  SELECT equipment_id,
    {{ALIGN_OFF}}
  FROM anchor_rows GROUP BY equipment_id
),
timed AS MATERIALIZED (
  SELECT o.*, CAST(EXTRACT(EPOCH FROM o.timestamp_utc) AS DOUBLE PRECISION) AS row_epoch,
    CASE WHEN c.equipment_id IS NULL OR {{ALIGN_ON_CLOCK}} OR (o.n_own = 0 AND {{ALIGN_NO_CONTEXT}}) THEN 1 ELSE 0 END AS on_clock
  FROM own_rows o LEFT JOIN clocks c ON c.equipment_id = o.equipment_id
),
carried AS MATERIALIZED (
  SELECT timed.*,
    {{ALIGN_SEEN}}
  FROM timed
  WINDOW w AS (PARTITION BY equipment_id ORDER BY timestamp_utc ROWS UNBOUNDED PRECEDING)
)
SELECT equipment_id, timestamp_utc,
  {{ALIGN_COLUMNS}}
FROM carried WHERE on_clock = 1
